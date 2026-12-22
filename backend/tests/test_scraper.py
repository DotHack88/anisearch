from pathlib import Path
from bs4 import BeautifulSoup
import pytest

from backend.scraper import AnimeWorldScraper


def _scraper_no_network(domain: str = "https://www.animeworld.ac") -> AnimeWorldScraper:
    """Scraper senza __init__ (salta _detect_domain, che fa fetch di rete).

    `domain` imposta BASE_URL: _parse_detail costruisce le URL episodio su
    quel dominio, quindi i test che simulano pagine .or.at lo mettono su .or.at.
    """
    s = AnimeWorldScraper.__new__(AnimeWorldScraper)
    s.domain = domain
    s._ep_video_cache = {}
    return s


# Pagina .ac (animeworld.ac): i bottoni episodio portano data-episode-id
# (id numerico della fonte) e data-id (short-id globalmente univoco).
# Bug 2026-12-22: il parser generava id "ep-{numero}" generici -> collisione
# sulla PK globale della tabella episode -> tutti gli anime servivano lo
# stesso video. DEVE usare lo short-id (data-id) come id episodio.
AC_EPISODE_PAGE = """
<html><body>
<a data-episode-id="52028" data-id="jp3MeY" data-episode-num="1" data-num="1"
   data-base="1" data-comment="1" href="/play/death-note-ita.aNHoM/jp3MeY" class="active">1</a>
<a data-episode-id="52029" data-id="3BmPog" data-episode-num="2" data-num="2"
   href="/play/death-note-ita.aNHoM/3BmPog">2</a>
<a data-episode-id="52030" data-id="xaWmIE" data-episode-num="3" data-num="3"
   href="/play/death-note-ita.aNHoM/xaWmIE">3</a>
</body></html>
"""

# Pagina .or.at (data-slug): formato legacy; l'id ep-N deve essere a sua
# volta scoped allo slug dell'anime per non collidere tra anime.
ORAT_EPISODE_PAGE = """
<html><body>
<a data-slug="3" href="/watch/super-cube-ugliv2/ep-3">3</a>
</body></html>
"""


def test_ac_episode_parser_uses_unique_short_ids():
    s = _scraper_no_network()
    soup = BeautifulSoup(AC_EPISODE_PAGE, "html.parser")
    eps = s._parse_detail(
        soup, "https://www.animeworld.ac/play/death-note-ita.aNHoM/jp3MeY"
    )["episodes"]

    # id = short-id della fonte (univoco globalmente), mai "ep-N" generico
    assert [e["id"] for e in eps] == ["jp3MeY", "3BmPog", "xaWmIE"]
    assert all(not e["id"].startswith("ep-") for e in eps)
    # numero episodio e titolo intatti
    assert [e["number"] for e in eps] == ["1", "2", "3"]
    # URL costruita dall'href reale della pagina .ac (/play/..., non /watch/...)
    assert eps[0]["url"] == "https://www.animeworld.ac/play/death-note-ita.aNHoM/jp3MeY"


def test_orat_slug_parser_scopes_ids_to_anime():
    s = _scraper_no_network(domain="https://animeworld.or.at")
    soup = BeautifulSoup(ORAT_EPISODE_PAGE, "html.parser")
    eps = s._parse_detail(
        soup, "https://animeworld.or.at/anime/super-cube-ugliv2"
    )["episodes"]

    assert eps, "nessun episodio estratto dal formato .or.at"
    assert eps[0]["id"] == "super-cube-ugliv2-ep-3"
    assert eps[0]["url"] == "https://animeworld.or.at/watch/super-cube-ugliv2/ep-3"


def test_ac_fallback_parser_uses_short_ids():
    """Fallback _parse_ac_episode_list (liste <li> nei server tab): stesso
    contratto — short-id pulito, mai prefisso ep-."""
    s = _scraper_no_network()
    html = """
    <html><body>
    <div class="server active"><ul class="widget-body">
      <li><a href="/play/death-note-ita.aNHoM/jp3MeY">1</a></li>
      <li><a href="/play/death-note-ita.aNHoM/3BmPog">2</a></li>
      <li><a href="/play/death-note-ita.aNHoM/xaWmIE">3</a></li>
      <li><a href="/play/death-note-ita.aNHoM/ZXFbr">4</a></li>
      <li><a href="/play/death-note-ita.aNHoM/QqQqq">5</a></li>
      <li><a href="/play/death-note-ita.aNHoM/AbCdE">6</a></li>
    </ul></div>
    </body></html>
    """
    soup = BeautifulSoup(html, "html.parser")
    eps = s._parse_ac_episode_list(soup, "death-note-ita")
    assert [e["id"] for e in eps][:3] == ["jp3MeY", "3BmPog", "xaWmIE"]
    assert all(not e["id"].startswith("ep-") for e in eps)


def test_home_scraper_parsing():
    html_path = Path(__file__).resolve().parent.parent.parent / "aw_home.html"
    if not html_path.exists():
        pytest.skip("aw_home.html non trovato nella root del workspace")

    with open(html_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    latest_episodes = []
    hotnew_widget = soup.select_one('.widget.hotnew')
    assert hotnew_widget is not None, "Widget hotnew non trovato"

    all_content = hotnew_widget.select_one('.content[data-name="all"]')
    assert all_content is not None, "Content data-name=all non trovato"

    for item in all_content.select('.item'):
        a_poster = item.select_one('a.poster')
        a_name = item.select_one('a.name')
        if not a_poster or not a_name:
            continue

        href = a_poster.get('href', '')
        parts = href.split('/')
        if len(parts) >= 4:
            anime_slug_id = parts[2]
            anime_id = anime_slug_id.split('.')[-1]
            episode_id = parts[3]
        else:
            continue

        img = a_poster.select_one('img')
        image_url = img.get('src') or img.get('data-src') if img else ''
        title = a_name.text.strip()
        ep_div = item.select_one('.ep')
        ep_text = ep_div.text.strip() if ep_div else ''
        dub_div = item.select_one('.dub')
        has_dub = bool(dub_div)

        latest_episodes.append({
            'anime_id': anime_id,
            'episode_id': episode_id,
            'title': title,
            'image': image_url,
            'episode': ep_text,
            'has_dub': has_dub
        })

    assert len(latest_episodes) > 0, "Nessun episodio estratto dal widget"
    first = latest_episodes[0]
    assert first['anime_id'] != ''
    assert first['episode_id'] != ''
    assert first['title'] != ''

