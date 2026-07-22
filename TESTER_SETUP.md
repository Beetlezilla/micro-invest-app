# Micro Invest — tester setup (about 10 minutes)

> **Template.** This is the onboarding sheet the *operator* of a Micro Invest
> instance gives to their testers. If you are running your own instance,
> replace `YOUR-MACHINE.YOUR-TAILNET.ts.net` throughout with your own Tailscale
> MagicDNS hostname (`tailscale status` shows it) and replace "the operator"
> with your own name before sending it to anyone.

Hello! You're testing Micro Invest: every time you tap your card, it invests a
small amount of **pretend money** into the stock of the company you bought
from (Costa coffee → Coca-Cola shares). No real money is ever involved.

**The honest bit first:** the pretend investing runs on the operator's own
computer, which means your real purchase info (shop name, amount, date —
nothing else) is stored there, and the operator can view your activity for
support and debugging — every such access is logged. Your data is never
shared with anyone else or sold, and you can quit and have it all deleted any
time. Only continue if you're comfortable with that.

## 1. Join the private network (~3 min)

1. Check your email for a **Tailscale invitation** from the operator and accept
   it (create the free account it asks for).
2. Install the **Tailscale** app from the App Store, sign in with that same
   account, and allow the VPN when it asks. Leave the toggle ON.

## 2. Create your account (~3 min)

3. In Safari, open: `https://YOUR-MACHINE.YOUR-TAILNET.ts.net:8443/app`
4. Tap **Create account** and enter the **invite code** Harrison gave you,
   plus your name, email, and a password (10+ characters).
5. The next screen shows two codes **once** — don't close it yet:
   - **Authenticator key**: open the **Passwords** app → **+** → add a
     **Verification Code** → **Enter Setup Key** → account `MicroInvest`,
     paste the key. (Or use Google Authenticator.)
   - **Purchase token**: copy it somewhere temporary (Notes) — you need it in
     step 8.
6. Sign in with your email, password, and the 6-digit code from your
   authenticator. You'll see your (empty) portfolio.
7. Tap **Share → Add to Home Screen** → name it "Micro Invest".

## 3. Connect your card taps (~4 min)

8. Open the **Shortcuts** app → **Automation** tab → **+** → choose
   **Transaction** → pick your card(s) → select **Run Immediately** → Next.
9. **Add Action** → search **"Get Contents of URL"** and add it, then tap the
   small **>** arrow to expand it:
   - URL: `https://YOUR-MACHINE.YOUR-TAILNET.ts.net/ingest/push`
   - **Method**: POST
   - **Headers**: add one — Key `X-Push-Token`, Value = *your purchase token
     from step 5*
   - **Request Body** (JSON): add two **Text** fields:
     - Key `descriptor` → tap the value box → choose **Shortcut Input** →
       tap the blue token → set to **Merchant**
     - Key `amount` → same → **Shortcut Input** → **Amount**
10. Done. Buy something small with Apple Pay — within seconds it appears in
    your Micro Invest app, invested into that brand's stock (or honestly
    skipped, with the reason shown, if the shop isn't a listed company).

**Notes:** the dashboard needs the Tailscale toggle ON (purchases record
regardless). If Harrison's PC is off, purchases made in that window won't be
captured. Prices are live; money is not. Have fun.
