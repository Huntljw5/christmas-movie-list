# Ultimate Christmas Movie List

Interactive, mobile-friendly catalog of Christmas movies, standalone TV specials, Christmas shorts, TV Christmas episodes, and music, documentary and faith titles.

Live site: https://huntljw5.github.io/christmas-movie-list/

## Update the site

From the project folder that holds the master CSVs and `build_site.py`:

    python3 build_site.py
    cd site
    git add -A
    git commit -m "Update Christmas movie list"
    git push

GitHub Pages redeploys from the `main` branch root, usually within about a minute.

`build_site.py` reads `movies_master.csv`, `tv_specials_master.csv`, `christmas_shorts_master.csv`, `tv_episodes_master.csv` and `verticals_master.csv`, and writes `index.html` (catalog embedded, no network fetch), `data.json`, `.nojekyll` and this README.

Watched marks are stored in each visitor's own browser (localStorage) and are never uploaded.
