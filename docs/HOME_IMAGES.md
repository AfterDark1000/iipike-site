# Homepage responsive images

Optional, homepage only. Configuration: `data/home_images.json`, schema 1, boolean enabled. Missing or invalid config is OFF. Initial deployment is OFF; activation separately reviewed.

Original `news.json.cover`, editorial uploads, article HTML/OG, RSS, social media and admin assets never use the derivatives. New WebP q78 derivatives live in `assets/thumbs/home-v1/` with original SHA256 and actual dimensions in their names. No upscaling or edits/deletes of originals. Publisher jobs never overwrite or delete prior derivative files. Increase directory version when changing the encoder policy. Existing files are reused; all builders plan bytes without writing until apply. Any decoder/encoder failure logs HOME_THUMB_FALLBACK and keeps the original tag. Check mode never generates/writes new files.

The site publisher, focus refresh and Dossier refresh stage only actual generated files; release verifier reproduces every new derivative from the current published source and rejects arbitrary paths, overwrites and noncanonical bytes. Other homepage projections are read-only and use existing derivatives or the original.

Rollback: set enabled=false, run the normal homepage refresh (triggered by config change). This recreates original HTML without touching source images, articles, RSS or publication state. Leave old derivatives in place during rollback (may be referenced by cached pages). The existing daily RSS media retention job also prunes only regular home-v1 derivatives present unchanged for at least 72 hours, after scanning the current site, the last successful Pages deployment, and every homepage revision in the grace window. Missing deployment evidence or history blocks removal. No extra scheduled job; no originals, articles, RSS or HTML are changed by thumbnail retention.

Lab comparison: PR #662, run 47762346970. Mobile Lighthouse 75→94, LCP 13.28→3.08 s, total weight 4368→540 KiB. Desktop 85→100, LCP 2.83→0.60 s. Localhost, external analytics blocked, not live PSI; repeat on production after activation. Contrast and unrelated layout changes excluded.
