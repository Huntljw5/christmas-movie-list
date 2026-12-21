# Ultimate Christmas Movie List

V3.0 (853 titles): adds a 25 Days of Christmas Countdown view with four shareable tracks (?view=countdown&track=family|cozy|comedy|grownup), family-night metadata and Kids age / Mood / Audience filters for all 338 TV Christmas episodes, and a social share preview card (og-card.png) with favicon.

Live site: https://huntljw5.github.io/christmas-movie-list/

## Rebuilding

    python3 build_site.py
    cd site && git add -A && git commit -m "Update list" && git push

GitHub Pages redeploys from the main branch root, usually within about a minute.

## Privacy

Watched and saved marks are stored in each visitor's own browser (localStorage) and are never uploaded.
