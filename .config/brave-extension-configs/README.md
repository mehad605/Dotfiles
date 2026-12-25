# Sanitized Brave Extension Configs

All files in this directory are **100% free of personal data, API keys, user IDs, cookies, tokens, and browsing history**.

| Extension | Config File | How to Restore on a New Machine |
|---|---|---|
| **SponsorBlock** | `sponsorblock.json` | Extension Options → Backup / Restore → Import JSON (your `userID` and stats are intentionally omitted) |
| **Video Speed Controller** | `video-speed-controller.json` | Extension Options (controller opacity `0.3`, size `14`, audio enabled) |
| **YTBlock** | `ytblock.json` | Extension Options → Import Settings (personal channel blocklists & API keys intentionally omitted) |
| **Search by Image** | `search-by-image.json` | Extension Options → Engines & Menu preferences |
| **KeePassXC-Browser** | *(excluded for security)* | Re-link directly with your local KeePassXC database (never commit database keys) |
| **Stylus** | *(no custom styles currently installed)* | Export/import custom CSS styles manually if you add any later |
| **Motrix Extension** | *(excluded for security)* | Uses default local RPC (`127.0.0.1:16800`); never commit RPC secrets |
