"""Password + TOTP multi-factor authentication, multi-user.

Every account has two factors: a password (knowledge) and a 6-digit rotating
code from an authenticator app (possession, RFC 6238 TOTP — standard library
only). Sessions are HMAC-signed cookies carrying the user id. Failed logins
are rate-limited per client.

Accounts are created by invitation only: the owner generates single-use
invite codes; registration burns one. First-run setup (empty database) binds
the owner account instead.

Paths that bypass the session gate carry their own protection:
/ingest/push (per-user bearer token), /links/callback (OAuth redirect),
/login* and /register (the gate itself), and the version banner at /.
"""

import base64
import hashlib
import hmac
import secrets as pysecrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.clock import utcnow
from ..db.models import InviteCode, Rules, User
from ..db.seed import seed_demo
from .schemas import RegisterBody

SESSION_COOKIE = "mi_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
PBKDF2_ITERATIONS = 200_000
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 300

router = APIRouter()

_failures: dict[str, list[float]] = {}


# --- primitives -----------------------------------------------------------------


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or pysecrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def new_totp_secret() -> str:
    return base64.b32encode(pysecrets.token_bytes(20)).decode()


def totp_code(secret_b32: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(secret_b32)
    counter = int((at if at is not None else time.time()) // step)
    digest = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0xF
    code = (int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF) % 10**digits
    return f"{code:0{digits}d}"


def verify_totp(secret_b32: str, code: str) -> bool:
    now = time.time()
    return any(
        hmac.compare_digest(totp_code(secret_b32, now + drift * 30), code.strip())
        for drift in (-1, 0, 1)
    )


def sign_session(secret_key: str, user_id: str, ttl: int = SESSION_TTL_SECONDS) -> str:
    expires = str(int(time.time()) + ttl)
    nonce = pysecrets.token_hex(8)
    payload = f"{user_id}.{expires}.{nonce}"
    sig = hmac.new(secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def session_user_id(secret_key: str, token: str | None) -> str | None:
    """Returns the authenticated user id, or None if the session is invalid."""
    if not token:
        return None
    try:
        user_id, expires, nonce, sig = token.split(".")
        payload = f"{user_id}.{expires}.{nonce}"
        expected = hmac.new(secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, expected) and time.time() < int(expires):
            return user_id
    except ValueError:
        pass
    return None


def _rate_limited(client_key: str) -> bool:
    now = time.time()
    recent = [t for t in _failures.get(client_key, []) if now - t < FAILURE_WINDOW_SECONDS]
    _failures[client_key] = recent
    return len(recent) >= MAX_FAILURES


def _record_failure(client_key: str):
    _failures.setdefault(client_key, []).append(time.time())


# --- endpoints --------------------------------------------------------------------


def get_session(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class SetupBody(BaseModel):
    password: str = Field(min_length=10, max_length=200)


class LoginBody(BaseModel):
    email: str | None = None  # omitted -> the owner account (single-user habit)
    password: str
    code: str = Field(min_length=6, max_length=8)


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request, session: Session = Depends(get_session)):
    user = seed_demo(session)
    mode = "setup" if not user.password_hash else "login"
    return HTMLResponse(_PAGE.replace("__MODE__", mode), headers={"Cache-Control": "no-store"})


@router.post("/login/setup")
def setup(body: SetupBody, session: Session = Depends(get_session)):
    """First-run bootstrap of the owner account only."""
    user = seed_demo(session)
    if user.password_hash:
        raise HTTPException(status_code=403, detail="already set up")
    user.password_hash = hash_password(body.password)
    user.totp_secret = new_totp_secret()
    user.is_admin = True
    session.flush()
    return {
        "ok": True,
        "totp_secret": user.totp_secret,
        "otpauth": f"otpauth://totp/MicroInvest:owner?secret={user.totp_secret}&issuer=MicroInvest",
    }


@router.post("/register")
def register(body: RegisterBody, request: Request, session: Session = Depends(get_session)):
    """Invitation-only account creation. Burns a single-use invite code."""
    client_key = request.client.host if request.client else "unknown"
    if _rate_limited(client_key):
        raise HTTPException(status_code=429, detail="too many attempts - wait a few minutes")

    invite = session.scalar(select(InviteCode).where(InviteCode.code == body.invite_code.strip()))
    if invite is None or invite.used_by is not None:
        _record_failure(client_key)
        raise HTTPException(status_code=403, detail="invalid or already-used invite code")
    email = body.email.strip().lower()
    if session.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="an account with this email already exists")

    user = User(
        name=body.name.strip(),
        email=email,
        password_hash=hash_password(body.password),
        totp_secret=new_totp_secret(),
        push_token=pysecrets.token_hex(16),
    )
    session.add(user)
    session.flush()
    session.add(Rules(user_id=user.id))
    invite.used_by = user.id
    invite.used_at = utcnow()
    session.flush()
    return {
        "ok": True,
        "totp_secret": user.totp_secret,
        "otpauth": f"otpauth://totp/MicroInvest:{email}?secret={user.totp_secret}&issuer=MicroInvest",
        "push_token": user.push_token,  # needed once, during iPhone Shortcut setup
    }


@router.post("/login")
def login(body: LoginBody, request: Request, session: Session = Depends(get_session)):
    client_key = request.client.host if request.client else "unknown"
    if _rate_limited(client_key):
        raise HTTPException(status_code=429, detail="too many attempts - wait a few minutes")

    if body.email:
        user = session.scalar(select(User).where(User.email == body.email.strip().lower()))
    else:
        user = seed_demo(session)  # owner shortcut: blank email
    if user is None or not user.password_hash:
        _record_failure(client_key)
        raise HTTPException(status_code=401, detail="wrong email, password or code")
    if not (
        verify_password(body.password, user.password_hash)
        and verify_totp(user.totp_secret, body.code)
    ):
        _record_failure(client_key)
        raise HTTPException(status_code=401, detail="wrong email, password or code")

    token = sign_session(request.app.state.session_secret, user.id)
    response = JSONResponse({"ok": True, "name": user.name})
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL_SECONDS, httponly=True, samesite="lax"
    )
    return response


@router.post("/logout")
def logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE)
    return response


_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Micro Invest — Sign in</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing:border-box; margin:0; }
  body { background:#000; color:#f2ede8; font-family:-apple-system,system-ui,sans-serif;
         min-height:100vh; display:flex; align-items:center; justify-content:center; padding:20px; }
  .box { width:100%; max-width:360px; background:#151210; border:1px solid #26201b;
         border-radius:16px; padding:22px; }
  h1 { font-size:14px; color:#ff6b00; letter-spacing:1.5px; margin-bottom:16px; }
  label { font-size:12px; color:#9a938b; display:block; margin:12px 0 5px; }
  input { width:100%; background:#0e0c0a; border:1px solid #26201b; border-radius:10px;
          color:#f2ede8; padding:12px; font-size:16px; }
  button { width:100%; margin-top:16px; border:0; border-radius:12px; padding:13px;
           font-size:15px; font-weight:750; background:#ff6b00; color:#000; }
  .err { color:#fb7185; font-size:13px; margin-top:10px; min-height:18px; }
  .secret { font-family:ui-monospace,monospace; font-size:14px; background:#0e0c0a;
            border-radius:10px; padding:12px; word-break:break-all; margin:10px 0; }
  .hint { font-size:12px; color:#9a938b; margin-top:8px; line-height:1.5; }
  .alt { text-align:center; margin-top:14px; font-size:13px; }
  .alt a { color:#ff6b00; text-decoration:none; }
</style></head><body>
<div class="box" id="box">
  <h1>MICRO INVEST</h1>
  <div id="content"></div>
  <div class="err" id="err"></div>
</div>
<script>
const MODE = "__MODE__";
const $ = id => document.getElementById(id);
async function post(url, body){
  const r = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const data = await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(data.detail || r.status);
  return data;
}
function renderLogin(){
  $("err").textContent = "";
  $("content").innerHTML = `
    <label>Email (owner: leave blank)</label><input type="email" id="em" autocomplete="username">
    <label>Password</label><input type="password" id="pw" autocomplete="current-password">
    <label>6-digit code from your authenticator</label>
    <input inputmode="numeric" pattern="[0-9]*" id="code" autocomplete="one-time-code">
    <button id="go">Sign in</button>
    <div class="alt">Have an invite code? <a href="#" id="toReg">Create account</a></div>`;
  $("go").onclick = async () => {
    $("err").textContent = "";
    try { await post("/login", {email: $("em").value || null, password: $("pw").value, code: $("code").value});
          location.href = "/app"; }
    catch(e){ $("err").textContent = e.message; }
  };
  $("toReg").onclick = (e) => { e.preventDefault(); renderRegister(); };
}
function renderRegister(){
  $("err").textContent = "";
  $("content").innerHTML = `
    <div class="hint">Invitation-only. Pretend money, but your real purchase data is stored on the
    operator's computer — only join if you're OK with that.</div>
    <label>Invite code</label><input id="inv" autocapitalize="characters">
    <label>Your name</label><input id="nm">
    <label>Email</label><input type="email" id="em" autocomplete="username">
    <label>Password (10+ characters)</label><input type="password" id="pw" autocomplete="new-password">
    <button id="go">Create account</button>
    <div class="alt"><a href="#" id="toLogin">Back to sign in</a></div>`;
  $("go").onclick = async () => {
    $("err").textContent = "";
    try {
      const d = await post("/register", {invite_code: $("inv").value, name: $("nm").value,
                                          email: $("em").value, password: $("pw").value});
      $("content").innerHTML = `
        <div class="hint"><b>Shown once — save both now.</b><br><br>
        1) Authenticator key — add to your authenticator app (iPhone: Passwords → + →
        Verification Code → Enter Setup Key), account "MicroInvest":</div>
        <div class="secret">${d.totp_secret}</div>
        <div class="hint">2) Your personal purchase token — you'll paste this into the iPhone
        Shortcut during setup:</div>
        <div class="secret">${d.push_token}</div>
        <button id="done">Saved both — sign in</button>`;
      $("done").onclick = () => { renderLogin(); };
    } catch(e){ $("err").textContent = e.message; }
  };
  $("toLogin").onclick = (e) => { e.preventDefault(); renderLogin(); };
}
function renderSetup(){
  $("content").innerHTML = `
    <div class="hint">First-time setup (owner account): choose a password (10+ characters).</div>
    <label>New password</label><input type="password" id="pw" autocomplete="new-password">
    <button id="go">Create</button>`;
  $("go").onclick = async () => {
    $("err").textContent = "";
    try {
      const data = await post("/login/setup", {password: $("pw").value});
      $("content").innerHTML = `
        <div class="hint">Add this key to your authenticator now — it is shown ONCE.</div>
        <div class="secret">${data.totp_secret}</div>
        <button id="done">I've added it — sign in</button>`;
      $("done").onclick = () => { renderLogin(); };
    } catch(e){ $("err").textContent = e.message; }
  };
}
MODE === "setup" ? renderSetup() : renderLogin();
</script></body></html>"""
