# EUC Leaderboards

[![License: MIT](https://img.shields.io/github/license/eried/eucviewer)](LICENSE)
[![EUC Viewer](https://img.shields.io/badge/Web-EUC_Viewer-39d98a)](https://github.com/eried/eucviewer)
[![EUC Planet](https://img.shields.io/badge/App-EUC_Planet-3DDC84?logo=googleplay&logoColor=white)](https://github.com/eried/eucplanet)
[![EUC Stats](https://img.shields.io/badge/Web-EUC_Stats-39d98a)](https://eucstats.ried.no)
[![Telegram](https://img.shields.io/badge/Telegram-EUCPlanetApp-26A5E4?logo=telegram&logoColor=white)](https://t.me/EUCPlanetApp)
[![Donate](https://img.shields.io/badge/Donate-PayPal-00457C?logo=paypal&logoColor=white)](https://www.paypal.com/donate/?hosted_button_id=AEB2RPZHNRTKG)

Public **GRATIS** leaderboards and a world heatmap for electric unicycle riders, [eucstats.ried.no](https://eucstats.ried.no). Works with [EUC Planet](https://github.com/eried/eucplanet). No mandatory account, subscription, payments, no email, no ads, and I don't sell your info

## Features

* **Lots of metrics.** Distance, top speed, g-force, sustained power and current, etc
* **Heatmap.** Where the riders actually ride
* **Crews.** A territory game on the same map. Start a crew or join one, use [EUC Planet](https://eucplanet.ried.no) as 2FA (Crew Pass)
* **Your language, your units.** Many languages and units

## Privacy

- The map never shows your **route**, your start point, or any line
- The flag next to your name is the one **you picked**, not reverse-geocoded from GPS
- You can opt out of public stats entirely, or delete everything
- **Crews is the one exception, and it is opt-in.** If you join a crew, the squares you ride are painted in your crew's colour and your name is on the crew's roster
- **[EUC Game](https://eucgame.ried.no)**, the browser game, is opt-in too. If you sign in there with your Crew Pass, your best laps are shown with your name. They have nothing to do with your real rides
- We keep aggregates, not details about rides

## Run it

```bash
pip install -r requirements.txt
uvicorn main:app --reload
# open http://127.0.0.1:8000
```

The admin panel lives at `/admin` (one-time TOTP enrollment on first visit)
