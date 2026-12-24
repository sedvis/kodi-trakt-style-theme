"""Generate xml/Home.xml (the skin lives at the repository root).

The home screen mirrors the Trakt web app: a Media / Shows / Movies switcher at the top, a floating
icon rail on the left, and horizontal rows fed by Elementum's Trakt routes. Edit ROWS to change them.
Also writes xml/Includes_HomeRows.xml and the generated timers in xml/Timers.xml.
"""
import os
import re

SKIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
E = "plugin://plugin.video.elementum"

# (list_id, mode, kind, label, path, flags)
#   kind: poster | landscape | calendar      flags: auth (needs Trakt sign-in), library (needs local library)
#   flag play: selecting an item plays it right away (default: open the info page first)
ROWS = [
    # ---- Media (mixed, like Trakt's home)
    (5101, "media", "landscape", "Continue Watching", f"{E}/shows/trakt/progress", {"auth", "play"}),
    (5102, "media", "calendar", "Calendar", f"{E}/shows/trakt/calendars/shows", {"auth"}),
    (5103, "media", "poster", "Watchlist · Movies", f"{E}/movies/trakt/watchlist", {"auth"}),
    (5104, "media", "poster", "Watchlist · Shows", f"{E}/shows/trakt/watchlist", {"auth"}),
    (5105, "media", "poster", "Recommended Movies", f"{E}/movies/trakt/recommendations", {"auth"}),
    (5106, "media", "poster", "Trending Movies", f"{E}/movies/trakt/trending", set()),
    (5107, "media", "poster", "Trending Shows", f"{E}/shows/trakt/trending", set()),
    (5108, "media", "poster", "In Progress · Library", "special://skin/playlists/inprogress_movies.xsp", {"library_movies"}),
    (5109, "media", "landscape", "Recently Added Episodes · Library", "videodb://recentlyaddedepisodes/", {"library_tv"}),
    # ---- Shows
    (5201, "shows", "landscape", "Continue Watching", f"{E}/shows/trakt/progress", {"auth", "play"}),
    (5202, "shows", "calendar", "Calendar", f"{E}/shows/trakt/calendars/shows", {"auth"}),
    (5203, "shows", "poster", "Trending", f"{E}/shows/trakt/trending", set()),
    (5204, "shows", "poster", "Popular", f"{E}/shows/trakt/popular", set()),
    (5205, "shows", "poster", "Anticipated", f"{E}/shows/trakt/anticipated", set()),
    (5206, "shows", "poster", "Recommended", f"{E}/shows/trakt/recommendations", {"auth"}),
    (5207, "shows", "poster", "Watchlist", f"{E}/shows/trakt/watchlist", {"auth"}),
    (5208, "shows", "calendar", "Premieres", f"{E}/shows/trakt/calendars/allpremieres", set()),
    (5209, "shows", "poster", "TV Shows · Library", "videodb://tvshows/titles/", {"library_tv"}),
    # ---- Movies
    (5301, "movies", "poster", "Trending", f"{E}/movies/trakt/trending", set()),
    (5302, "movies", "landscape", "Box Office", f"{E}/movies/trakt/boxoffice", set()),
    (5303, "movies", "poster", "Anticipated", f"{E}/movies/trakt/anticipated", set()),
    (5304, "movies", "poster", "Popular", f"{E}/movies/trakt/popular", set()),
    (5305, "movies", "poster", "Recommended", f"{E}/movies/trakt/recommendations", {"auth"}),
    (5306, "movies", "poster", "Watchlist", f"{E}/movies/trakt/watchlist", {"auth"}),
    (5307, "movies", "poster", "Top Rated", f"{E}/movies/top", set()),
    (5308, "movies", "poster", "Movies · Library", "videodb://movies/titles/", {"library_movies"}),
]

ICONS = {"Continue Watching": "trakt/icons/section.png"}

MODE_EXP = {"media": "$EXP[home_mode_media]", "shows": "$EXP[home_mode_shows]", "movies": "$EXP[home_mode_movies]"}

# Staggered loading. Every Elementum row is a separate plugin call, and each one starts its own
# Python interpreter (Elementum does not reuse it), while Kodi runs at most three such jobs at once
# and the artwork waits behind them. On a low-end box (Amlogic S905X4, 32-bit Kodi) a whole tab at
# once kept the CPU busy for seconds and the first rows came up last. So the Elementum rows of a
# tab load in waves: WAVE_SIZE rows right away, the next WAVE_SIZE WAVE_DELAY seconds later, and so
# on. Library rows are cheap database queries and always load in the first wave.
WAVE_SIZE = 3
WAVE_DELAY = 2  # seconds between waves
WAVE_PROP = "Window(home).Property(trakt_rows_wave)"

# No Elementum rows during playback. Kodi marks every home row stale when playback starts and
# stops (OnPlay / OnStop), and a stale row re-reads its content even with an empty path. Playback
# started from Home therefore queued all seven Elementum calls in the frames before full-screen
# video took over; on the box they ran during the first ~25 seconds of every video, next to the
# torrent stream starting up. While media plays the Elementum rows have no content path, unless
# Home itself was opened during playback (browsing with the video in the background) or the
# playback is audio only. The test is Player.HasMedia: it is true from the moment the file opens,
# before OnPlay; Player.HasVideo only turns true once the streams are open, which is too late.
# Full-screen video clears the wave, so Home loads its rows again in waves the next time it opens.
PLAYING_OK_PROP = "Window(home).Property(trakt_rows_during_playback)"
ROWS_ACTIVE = f"[!Player.HasMedia | Player.HasAudio | !String.IsEmpty({PLAYING_OK_PROP})]"

# A tab that has loaded keeps its rows. Starting the waves empties the paths of the later waves for
# a moment, and a changed path makes Kodi fetch the row again, so without this mark every switch
# back to a tab would call Elementum for most of its rows. Set when leaving a loaded tab; cleared
# by full-screen video and by a retry.
def loaded_prop(mode):
    return f"trakt_rows_loaded_{mode}"


# Retry. Elementum answers late or not at all while it updates itself (it downloads its binaries
# again, about a minute on the box). The rows' calls fail, Kodi does not repeat them, and an empty
# row is hidden and never processed again, so Home stayed empty until Kodi was restarted. When the
# first wave of the visible tab ends up without a single item, a skin timer waits RETRY_DELAY
# seconds, empties the paths for a second (an unchanged path is not fetched again) and starts the
# waves over. That repeats while the whole tab is empty. If later rows did load, the first wave is
# tried again only once, because those rows can simply have nothing in them.
RETRY_DELAY = 10
RETRIED_PROP = "trakt_rows_retried"
# Set once a tab came back completely empty: Home then shows the "Waiting for Elementum" card (5093)
# above the rows until one of them loads. Without a focusable control in the rows list Kodi gives
# the focus to nothing at all and the remote stops working, so while the tab is empty and the card
# is not up yet the invisible button 5094 holds the focus.
WAITING_PROP = "trakt_rows_waiting"
ROWS_WAITING = f"$EXP[elementum_on] + $EXP[trakt_rows_active] + $EXP[trakt_rows_empty] + !String.IsEmpty(Window(home).Property({WAITING_PROP}))"


def row_waves(signed_in):
    """list_id -> wave number (1 = load right away). Without Trakt sign-in the personal rows are
    not loaded at all, so they do not count."""
    waves, seen = {}, {}
    for list_id, mode, kind, label, path, flags in ROWS:
        if path.startswith(E) and (signed_in or "auth" not in flags):
            n = seen.get(mode, 0)
            seen[mode] = n + 1
            waves[list_id] = 1 + n // WAVE_SIZE
        else:
            waves[list_id] = 1
    return waves


WAVES = row_waves(signed_in=True)
WAVES_SIGNED_OUT = row_waves(signed_in=False)
LAST_WAVE = max(WAVES.values())


def wave_ready(list_id):
    """Condition under which an Elementum row may load: its wave has started and no media plays
    (see ROWS_ACTIVE). "" for library rows, which always load."""
    def ready(wave):
        return f"Integer.IsGreaterOrEqual({WAVE_PROP},{wave})"
    list_id, mode, kind, label, path, flags = next(r for r in ROWS if r[0] == list_id)
    if not path.startswith(E):
        return ""
    w_in = WAVES[list_id]
    w_out = w_in if "auth" in flags else WAVES_SIGNED_OUT[list_id]  # personal rows: signed in only
    if w_in == w_out:
        wave = ready(w_in)
    else:
        wave = (f"[[$EXP[trakt_signed_in] + {ready(w_in)}] | "
                f"[!$EXP[trakt_signed_in] + {ready(w_out)}]]")
    loaded = f"!String.IsEmpty(Window(home).Property({loaded_prop(mode)}))"
    return f"[$EXP[trakt_rows_active] + [{wave} | {loaded}]]"


def row_expressions():
    """Expressions about the visible tab's Elementum rows, for the retry (see RETRY_DELAY)."""
    def has_items(list_id):
        return f"Integer.IsGreater(Container({list_id}).NumItems,0)"
    def none_filled(ids):
        return " + ".join(f"!{has_items(i)}" for i in ids)
    empty, busy, first = [], [], []
    for mode, exp in MODE_EXP.items():
        rows = [(r[0], r[5]) for r in ROWS if r[1] == mode and r[4].startswith(E)]
        empty.append(f"[{exp} + {none_filled(i for i, _ in rows)}]")
        # A personal row is not processed while signed out and could look busy forever.
        updating = " | ".join(f"[$EXP[trakt_signed_in] + Container({i}).IsUpdating]" if "auth" in fl
                              else f"Container({i}).IsUpdating" for i, fl in rows)
        busy.append(f"[{exp} + [{updating}]]")
        w_in = [i for i, _ in rows if WAVES[i] == 1]
        w_out = [i for i, fl in rows if "auth" not in fl and WAVES_SIGNED_OUT[i] == 1]
        first.append(f"[{exp} + [[$EXP[trakt_signed_in] + {none_filled(w_in)}] | "
                     f"[!$EXP[trakt_signed_in] + {none_filled(w_out)}]]]")
    failed = " + ".join([
        "Window.IsActive(home)",
        "!System.HasActiveModalDialog",  # with a dialog open, Container(id) looks inside the dialog
        "String.IsEmpty(Window(home).Property(trakt_rows_kick))",
        f"Integer.IsGreaterOrEqual({WAVE_PROP},{LAST_WAVE})",
        "$EXP[elementum_on]",
        "$EXP[trakt_rows_active]",
        "$EXP[trakt_rows_first_empty]",
        "!$EXP[trakt_rows_busy]",
        f"[$EXP[trakt_rows_empty] | String.IsEmpty(Window(home).Property({RETRIED_PROP}))]",
    ])
    return {
        "trakt_rows_active": ROWS_ACTIVE,
        "trakt_rows_empty": f"[{' | '.join(empty)}]",
        "trakt_rows_busy": f"[{' | '.join(busy)}]",
        "trakt_rows_first_empty": f"[{' | '.join(first)}]",
        "trakt_rows_failed": f"[{failed}]",
    }


def expand(cond, exps):
    """Replace $EXP[name] by its text: Kodi does not resolve expressions in Timers.xml."""
    while "$EXP[" in cond:
        cond = re.sub(r"\$EXP\[(\w+)\]", lambda m: f"[{exps[m.group(1)]}]", cond)
    return cond


def retry_timer():
    with open(os.path.join(SKIN, "xml", "Includes_Trakt.xml"), encoding="utf-8") as f:
        exps = dict(re.findall(r'<expression name="(\w+)">(.*?)</expression>', f.read()))
    exps.update(row_expressions())
    failed = expand("$EXP[trakt_rows_failed]", exps)
    empty = expand("$EXP[trakt_rows_empty]", exps)
    actions = [(f"{failed} + {empty}", f"ClearProperty({RETRIED_PROP},home)"),
               (f"{failed} + !{empty}", f"SetProperty({RETRIED_PROP},1,home)")]
    restart = [f"ClearProperty({loaded_prop(m)},home)" for m in MODE_EXP]
    restart += ["SetProperty(trakt_rows_kick,1,home)", "ClearProperty(trakt_rows_wave,home)"]
    for wave in range(1, LAST_WAVE + 1):
        secs = 1 + (wave - 1) * WAVE_DELAY
        restart.append(f"AlarmClock(trakt_rows_wave{wave},SetProperty(trakt_rows_wave,{wave},home),00:{secs:02d},silent)")
    restart.append(f"AlarmClock(trakt_rows_kick,ClearProperty(trakt_rows_kick,home),00:{2 + (LAST_WAVE - 1) * WAVE_DELAY:02d},silent)")
    actions += [(failed, a) for a in restart]
    onstop = "".join(f'        <onstop condition="{c}">{a}</onstop>\n' for c, a in actions)
    return f"""    <timer>
        <name>trakt_rows_retry</name>
        <description>Trakt Style: load the Elementum home rows again when they came back empty (see RETRY_DELAY in tools/build_home.py)</description>
        <start reset="true">{failed}</start>
        <onstart condition="{empty}">SetProperty({WAITING_PROP},1,home)</onstart>
        <stop>!{failed} | Integer.IsGreaterOrEqual(Skin.TimerElapsedSecs(trakt_rows_retry),{RETRY_DELAY})</stop>
{onstop}    </timer>
"""


# Context menu entries that open a page. Elementum's entries "Open <show>", "Return to TV Shows" and
# "Return to Movies" run Container.Update(url), which Kodi only carries out in a media window: chosen
# on Home they did nothing. xml/DialogContextMenu.xml notes which button was pressed in MENU_PROP,
# and once the menu has closed this timer opens the same page in the Videos window, so that Back
# leads to Home again. It has to wait for the menu to close: until then ListItem does not resolve to
# the focused item of the row. An add-on's own entries come first in the menu, in order, so button
# 1001 + n is the item's contextmenuaction(n).
MENU_PROP = "trakt_menu_button"
MENU_BUTTON_START = 1001
MENU_ENTRIES = 12
MENU_PAGES = [  # (part of the entry's url, page to open)
    ("/seasons", f"{E}/show/$INFO[ListItem.Property(showtmdbid)]/seasons"),
    (f"{E}/shows/", f"{E}/shows/"),
    (f"{E}/movies/", f"{E}/movies/"),
]


def menu_timer():
    pressed = f"String.IsEmpty(Window(home).Property({MENU_PROP}))"
    opens = ""
    for part, page in MENU_PAGES:
        entries = " | ".join(
            f"[String.IsEqual(Window(home).Property({MENU_PROP}),{MENU_BUTTON_START + n}) + "
            f"String.StartsWith(ListItem.Property(contextmenuaction({n})),Container.Update) + "
            f"String.Contains(ListItem.Property(contextmenuaction({n})),{part})]"
            for n in range(MENU_ENTRIES))
        opens += (f'        <onstart condition="Window.IsActive(home) + [{entries}]">'
                  f'ActivateWindow(Videos,"{page}",return)</onstart>\n')
    return f"""    <timer>
        <name>trakt_menu_page</name>
        <description>Trakt Style: open the page of a context menu entry chosen on Home (see MENU_PAGES in tools/build_home.py)</description>
        <start reset="true">!{pressed} + !Window.IsVisible(contextmenu) + !System.HasActiveModalDialog</start>
        <stop>{pressed}</stop>
        <onstart>ClearProperty({MENU_PROP},home)</onstart>
{opens}    </timer>
"""


TIMER_BEGIN = "    <!-- BEGIN GENERATED by tools/build_home.py -->\n"
TIMER_END = "    <!-- END GENERATED -->\n"


def write_timers():
    path = os.path.join(SKIN, "xml", "Timers.xml")
    with open(path, encoding="utf-8") as f:
        xml = f.read()
    if TIMER_BEGIN in xml:
        xml = xml[:xml.index(TIMER_BEGIN)] + xml[xml.index(TIMER_END) + len(TIMER_END):]
    xml = xml.replace("</timers>", TIMER_BEGIN + retry_timer() + menu_timer() + TIMER_END + "</timers>")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)


def wave_start_actions(condition=None):
    """Start the waves: wave 1 now, the next ones by timer. trakt_rows_kick keeps the tab's rows
    shown (and so processed) until the last wave has started: a hidden row never re-reads its
    content path and would not notice that its wave began (see the Rows notes in
    Includes_Trakt.xml). The timers are silent; re-arming a running one replaces it quietly."""
    cond = f' condition="{condition}"' if condition else ""
    actions = [f"SetProperty(trakt_rows_kick,1,home)"]
    for wave in range(2, LAST_WAVE + 1):
        secs = (wave - 1) * WAVE_DELAY
        actions.append(f"AlarmClock(trakt_rows_wave{wave},SetProperty(trakt_rows_wave,{wave},home),00:{secs:02d},silent)")
    kick_secs = (LAST_WAVE - 1) * WAVE_DELAY + 1
    actions.append(f"AlarmClock(trakt_rows_kick,ClearProperty(trakt_rows_kick,home),00:{kick_secs:02d},silent)")
    # Last, so that the conditions of the actions above still see the old value.
    actions.append("SetProperty(trakt_rows_wave,1,home)")
    return actions, cond


def row_condition(mode, path, flags):
    cond = [MODE_EXP[mode]]
    if path.startswith(E):
        cond.append("$EXP[elementum_on]")
    if "auth" in flags:
        cond.append("$EXP[trakt_signed_in]")
    if "library_movies" in flags:
        cond.append("Library.HasContent(movies) + !Skin.HasSetting(home_no_library)")
    if "library_tv" in flags:
        cond.append("Library.HasContent(tvshows) + !Skin.HasSetting(home_no_library)")
    return " + ".join(cond)


def row_path_variable(list_id, mode, kind, label, path, flags):
    """The row's content path, empty while the row is not shown. Kodi's directory provider does
    not fetch an empty path, so only the rows of the active tab (and the personal rows only when
    Trakt is connected) call Elementum, instead of every row of every tab at once."""
    path_xml = path.replace("&", "&amp;")
    cond = row_condition(mode, path, flags)
    if wave_ready(list_id):
        cond += " + " + wave_ready(list_id)
    return (
        f'\t<variable name="TraktRowPath_{list_id}">\n'
        f'\t\t<value condition="{cond}">{path_xml}</value>\n'
        f"\t</variable>\n"
    )


def row_xml(list_id, mode, kind, label, path, flags):
    visible = row_condition(mode, path, flags)
    inc = {"poster": "TraktPosterRow", "landscape": "TraktLandscapeRow", "calendar": "TraktLandscapeRow"}[kind]
    extra = ""
    if kind == "calendar":
        extra = (
            '\t\t\t\t\t\t<param name="pill_right">$INFO[ListItem.Premiered]</param>\n'
            '\t\t\t\t\t\t<param name="pill_right_visible">true</param>\n'
        )
    if "play" in flags:
        extra += '\t\t\t\t\t\t<param name="open_info">false</param>\n'
    if wave_ready(list_id):
        # Until its wave starts the row shows the loading skeleton.
        extra += f'\t\t\t\t\t\t<param name="waiting">!{wave_ready(list_id)}</param>\n'
    return (
        f'\t\t\t\t\t<include content="{inc}">\n'
        f'\t\t\t\t\t\t<param name="list_id">{list_id}</param>\n'
        f'\t\t\t\t\t\t<param name="label">{label}</param>\n'
        f'\t\t\t\t\t\t<param name="path">$VAR[TraktRowPath_{list_id}]</param>\n'
        f'\t\t\t\t\t\t<param name="visible">{visible}</param>\n'
        f"{extra}"
        f"\t\t\t\t\t</include>\n"
    )


def nav_tab(btn_id, left, mode, label, icon, onleft, onright):
    active = MODE_EXP[mode]
    actions, cond = wave_start_actions(f"!{active}")
    waves = "".join(
        f'\t\t\t\t\t<onclick condition="{exp} + Integer.IsGreaterOrEqual({WAVE_PROP},{LAST_WAVE}) + '
        f'!$EXP[trakt_rows_empty]">SetProperty({loaded_prop(m)},1,home)</onclick>\n'
        for m, exp in MODE_EXP.items() if m != mode)
    waves += "".join(f"\t\t\t\t\t<onclick{cond}>{a}</onclick>\n" for a in [f"ClearProperty({WAITING_PROP},home)"] + actions)
    return f"""			<control type="group">
				<left>{left}</left>
				<top>6</top>
				<width>176</width>
				<height>48</height>
				<control type="image">
					<texture colordiffuse="accent" border="24">trakt/frames/pill48.png</texture>
					<visible>{active}</visible>
				</control>
				<control type="button" id="{btn_id}">
					<texturefocus colordiffuse="text_hi" border="24">trakt/frames/pill48-ring.png</texturefocus>
					<texturenofocus />
					<label></label>
					<onclick>Skin.SetString(home_mode,{mode})</onclick>
					<!-- Rows of the new tab are hidden and so never re-read their (now non-empty) content
					     path; keep them shown while their waves start (see the Rows notes in Includes_Trakt.xml). -->
{waves}					<onleft>{onleft}</onleft>
					<onright>{onright}</onright>
					<onup>noop</onup>
					<ondown>5000</ondown>
				</control>
				<control type="image">
					<left>26</left>
					<top>11</top>
					<width>26</width>
					<height>26</height>
					<texture colordiffuse="text_hi">trakt/icons/{icon}.png</texture>
					<visible>{active} | Control.HasFocus({btn_id})</visible>
				</control>
				<control type="image">
					<left>26</left>
					<top>11</top>
					<width>26</width>
					<height>26</height>
					<texture colordiffuse="text_lo">trakt/icons/{icon}.png</texture>
					<visible>!{active} + !Control.HasFocus({btn_id})</visible>
				</control>
				<control type="label">
					<left>62</left>
					<width>110</width>
					<aligny>center</aligny>
					<font>t_nav</font>
					<textcolor>text_hi</textcolor>
					<label>{label}</label>
					<visible>{active} | Control.HasFocus({btn_id})</visible>
				</control>
				<control type="label">
					<left>62</left>
					<width>110</width>
					<aligny>center</aligny>
					<font>t_nav</font>
					<textcolor>text_lo</textcolor>
					<label>{label}</label>
					<visible>!{active} + !Control.HasFocus({btn_id})</visible>
				</control>
			</control>
"""


def rail_item(btn_id, icon, label, onclick, current="false", up_id="noop", down_id="noop"):
    """onclick: list of actions; an action is a string or a (condition, action) pair."""
    def click(c):
        if isinstance(c, tuple):
            return f'\t\t\t\t\t<onclick condition="{c[0]}">{c[1]}</onclick>\n'
        return f"\t\t\t\t\t<onclick>{c}</onclick>\n"
    clicks = "".join(click(c) for c in onclick)
    return f"""				<control type="group">
					<width>360</width>
					<height>72</height>
					<control type="button" id="{btn_id}">
						<left>6</left>
						<top>4</top>
						<width>64</width>
						<height>64</height>
						<texturefocus colordiffuse="accent" border="18">trakt/frames/rr16.png</texturefocus>
						<texturenofocus />
						<label></label>
{clicks}						<onup>{up_id}</onup>
						<ondown>{down_id}</ondown>
						<onleft>noop</onleft>
						<onright>5000</onright>
					</control>
					<control type="image">
						<left>21</left>
						<top>19</top>
						<width>34</width>
						<height>34</height>
						<texture colordiffuse="text_hi">trakt/icons/{icon}.png</texture>
						<visible>Control.HasFocus({btn_id}) | !({current})</visible>
					</control>
					<control type="image">
						<left>21</left>
						<top>19</top>
						<width>34</width>
						<height>34</height>
						<texture colordiffuse="accent_light">trakt/icons/{icon}.png</texture>
						<visible>!Control.HasFocus({btn_id}) + {current}</visible>
					</control>
					<control type="group">
						<left>96</left>
						<top>14</top>
						<visible>Control.HasFocus({btn_id})</visible>
						<animation effect="fade" time="150">Visible</animation>
						<animation effect="slide" start="-10,0" end="0,0" time="150">Visible</animation>
						<control type="image">
							<width>210</width>
							<height>44</height>
							<texture colordiffuse="surface_hi" border="22">trakt/frames/pill44.png</texture>
						</control>
						<control type="label">
							<left>20</left>
							<width>180</width>
							<height>44</height>
							<aligny>center</aligny>
							<font>t_label</font>
							<textcolor>text_hi</textcolor>
							<label>{label}</label>
						</control>
					</control>
				</control>
"""


def build():
    rows = "".join(row_xml(*r) for r in ROWS)
    # Home opens for the first time in a session, or again after full-screen video: start the
    # waves. Kodi allocates the rows before it runs onload; the Elementum rows have an empty path
    # then and load nothing until their wave starts. Opened during playback, Home may load its
    # Elementum rows (ROWS_ACTIVE).
    actions, cond = wave_start_actions(f"String.IsEmpty({WAVE_PROP})")
    first_load = ('\t<onload condition="Player.HasMedia">'
                  "SetProperty(trakt_rows_during_playback,1,home)</onload>\n")
    first_load += "".join(f"\t<onload{cond}>{a}</onload>\n" for a in actions)
    rail = "".join([
        rail_item(9001, "search", "Search", ["ActivateWindow(1107)"], up_id="101", down_id="9002"),
        rail_item(9002, "home", "Home", ["SetFocus(5000)"], current="true", up_id="9001", down_id="9003"),
        rail_item(9003, "discover", "Discover", [f"ActivateWindow(Videos,{E}/,return)"], up_id="9002", down_id="9004"),
        rail_item(9004, "lists", "Lists", [
            ("$EXP[home_mode_shows]", f"ActivateWindow(Videos,{E}/shows/trakt/lists/,return)"),
            ("!$EXP[home_mode_shows]", f"ActivateWindow(Videos,{E}/movies/trakt/lists/,return)"),
        ], up_id="9003", down_id="9005"),
        rail_item(9005, "library", "Library", ["ActivateWindow(Videos,library://video/,return)"], up_id="9004", down_id="9006"),
        rail_item(9006, "addons", "Add-ons", ["ActivateWindow(Videos,addons://sources/video/,return)"], up_id="9005", down_id="9007"),
        rail_item(9007, "settings", "Settings", ["ActivateWindow(Settings)"], up_id="9006", down_id="9010"),
    ])
    tabs = (
        nav_tab(101, 6, "media", "Media", "media", 9000, 102)
        + nav_tab(102, 188, "shows", "Shows", "shows", 101, 103)
        + nav_tab(103, 370, "movies", "Movies", "movies", 102, "noop")
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- GENERATED by tools/build_home.py - edit the generator, not this file. -->
<window>
	<defaultcontrol always="true">5000</defaultcontrol>
	<backgroundcolor>background</backgroundcolor>
	<!-- Start-up jump into Elementum (set by Startup.xml); opened from here so Back returns to Home. -->
	<onload condition="String.IsEqual(Window(home).Property(trakt_autostart),1) + String.IsEqual(Skin.String(startup_target),elementum)">ActivateWindow(Videos,"plugin://plugin.video.elementum/",return)</onload>
	<onload condition="String.IsEqual(Window(home).Property(trakt_autostart),1) + String.IsEqual(Skin.String(startup_target),movies)">ActivateWindow(Videos,"plugin://plugin.video.elementum/movies/",return)</onload>
	<onload condition="String.IsEqual(Window(home).Property(trakt_autostart),1) + String.IsEqual(Skin.String(startup_target),shows)">ActivateWindow(Videos,"plugin://plugin.video.elementum/shows/",return)</onload>
	<onload>ClearProperty(trakt_autostart,home)</onload>
	<!-- Home rows load in waves (tools/build_home.py, WAVE_SIZE). -->
{first_load}	<onload condition="String.IsEmpty(Window(home).Property(trakt_wheel_synced))">RunScript(special://skin/scripts/home_wheel.py)</onload>
	<!-- Show the skin version once after it changes (repository update or first install). -->
	<onload condition="String.IsEmpty(Skin.String(seen_version))">Notification(Trakt Style,Version $INFO[System.AddonVersion(skin.traktstyle)] installed,6000,special://skin/resources/icon.png)</onload>
	<onload condition="!String.IsEmpty(Skin.String(seen_version)) + !String.IsEqual(Skin.String(seen_version),System.AddonVersion(skin.traktstyle))">Notification(Trakt Style,Updated to version $INFO[System.AddonVersion(skin.traktstyle)],6000,special://skin/resources/icon.png)</onload>
	<onload condition="!String.IsEqual(Skin.String(seen_version),System.AddonVersion(skin.traktstyle))">Skin.SetString(seen_version,$INFO[System.AddonVersion(skin.traktstyle)])</onload>
	<controls>
		<include>TraktBackground</include>
		<control type="videowindow">
			<depth>DepthBackground</depth>
			<include>FullScreenDimensions</include>
			<visible>Player.HasVideo + !Slideshow.IsActive</visible>
		</control>
		<!-- Backdrop of the focused card, faded into the ink like Trakt's hero cards -->
		<control type="group">
			<depth>DepthBackground</depth>
			<visible>Skin.HasSetting(home_backdrop) + !Player.HasVideo</visible>
			<animation effect="fade" start="0" end="100" time="400">WindowOpen</animation>
			<animation effect="fade" start="100" end="0" time="250">WindowClose</animation>
			<control type="image">
				<left>620</left>
				<top>0</top>
				<width>1300</width>
				<height>732</height>
				<aspectratio>scale</aspectratio>
				<fadetime>500</fadetime>
				<texture background="true" colordiffuse="60FFFFFF">$VAR[HomeBackdropVar]</texture>
			</control>
			<control type="image">
				<left>620</left>
				<top>0</top>
				<width>760</width>
				<height>732</height>
				<texture colordiffuse="ink">trakt/gradients/left.png</texture>
			</control>
			<control type="image">
				<left>620</left>
				<top>300</top>
				<width>1300</width>
				<height>432</height>
				<texture colordiffuse="ink">trakt/gradients/bottom.png</texture>
			</control>
			<control type="image">
				<left>620</left>
				<top>0</top>
				<width>1300</width>
				<height>150</height>
				<texture colordiffuse="99000000">trakt/gradients/top.png</texture>
			</control>
		</control>

		<!-- ================================================================ Content rows -->
		<control type="grouplist" id="5000">
			<left>138</left>
			<top>104</top>
			<width>1782</width>
			<bottom>0</bottom>
			<orientation>vertical</orientation>
			<itemgap>6</itemgap>
			<scrolltime tween="cubic" easing="out">420</scrolltime>
			<onup condition="$EXP[home_mode_media]">101</onup>
			<onup condition="$EXP[home_mode_shows]">102</onup>
			<onup condition="$EXP[home_mode_movies]">103</onup>
			<!-- Without this the grouplist wraps Down from the last row to the first one. -->
			<ondown>noop</ondown>
			<onleft>9000</onleft>
			<usecontrolcoords>true</usecontrolcoords>
			<animation effect="fade" start="100" end="45" time="200" condition="ControlGroup(9000).HasFocus | Control.HasFocus(9010)">Conditional</animation>
			<animation effect="fade" start="0" end="100" time="350">WindowOpen</animation>
			<include content="TraktHomeNotice">
				<param name="id">5091</param>
				<param name="title">Connect Trakt in Elementum</param>
				<param name="text">Sign in to Trakt in Elementum's settings and your Continue Watching, Calendar and Watchlist rows will appear here.</param>
				<param name="button">Open Elementum settings</param>
				<param name="onclick">Addon.OpenSettings(plugin.video.elementum)</param>
				<param name="visible">$EXP[elementum_on] + String.IsEmpty(Addon.SettingStr(plugin.video.elementum,trakt_token)) + !$EXP[home_mode_movies]</param>
			</include>
			<include content="TraktHomeNotice">
				<param name="id">5092</param>
				<param name="title">Elementum isn't enabled</param>
				<param name="text">The Trakt rows on this screen come from the Elementum add-on. Install or enable it, then come back.</param>
				<param name="button">Open add-ons</param>
				<param name="onclick">ActivateWindow(AddonBrowser)</param>
				<param name="visible">!$EXP[elementum_on]</param>
			</include>
			<include content="TraktHomeNotice">
				<param name="id">5093</param>
				<param name="title">Waiting for Elementum</param>
				<param name="text">Elementum hasn't answered yet. It may still be starting or updating. Your rows will appear here on their own once it is ready.</param>
				<param name="button">Try again now</param>
				<param name="onclick">Skin.TimerStop(trakt_rows_retry)</param>
				<param name="visible">{ROWS_WAITING}</param>
			</include>
			<!-- Holds the focus while no row has loaded yet (see WAITING_PROP in tools/build_home.py). -->
			<control type="button" id="5094">
				<top>-6</top>
				<width>1</width>
				<height>0</height>
				<label></label>
				<texturefocus />
				<texturenofocus />
				<onleft>9000</onleft>
				<onright>noop</onright>
				<visible>$EXP[trakt_rows_empty] + ![{ROWS_WAITING}]</visible>
			</control>
{rows}		</control>

		<!-- ================================================================ Top bar -->
		<control type="image">
			<left>0</left>
			<top>0</top>
			<width>1920</width>
			<height>130</height>
			<texture colordiffuse="ink">trakt/gradients/top.png</texture>
		</control>
		<control type="group" id="100">
			<left>681</left>
			<top>20</top>
			<width>558</width>
			<height>60</height>
			<control type="image">
				<texture colordiffuse="ink_deep" border="28">trakt/frames/pill56.png</texture>
			</control>
{tabs}		</control>
		<control type="grouplist">
			<right>40</right>
			<top>24</top>
			<width>700</width>
			<height>52</height>
			<orientation>horizontal</orientation>
			<align>right</align>
			<itemgap>26</itemgap>
			<usecontrolcoords>true</usecontrolcoords>
			<control type="group">
				<width>270</width>
				<visible>$EXP[elementum_on]</visible>
				<control type="image">
					<texture colordiffuse="accent" border="24">trakt/frames/pill48-ring.png</texture>
					<height>52</height>
				</control>
				<control type="image">
					<left>8</left>
					<top>8</top>
					<width>36</width>
					<height>36</height>
					<texture colordiffuse="accent">trakt/frames/circle.png</texture>
				</control>
				<control type="image">
					<left>16</left>
					<top>16</top>
					<width>20</width>
					<height>20</height>
					<texture colordiffuse="text_hi">trakt/icons/user.png</texture>
				</control>
				<control type="label">
					<left>56</left>
					<right>20</right>
					<height>52</height>
					<aligny>center</aligny>
					<font>t_label_b</font>
					<textcolor>text_hi</textcolor>
					<label>$VAR[TraktUserLabel]</label>
				</control>
			</control>
			<control type="label">
				<width>auto</width>
				<height>52</height>
				<aligny>center</aligny>
				<font>t_clock</font>
				<textcolor>text_hi</textcolor>
				<label>$INFO[System.Time]</label>
			</control>
		</control>

		<!-- ================================================================ Left rail -->
		<control type="image">
			<left>26</left>
			<top>262</top>
			<width>84</width>
			<height>524</height>
			<texture colordiffuse="ink_deep" border="26">trakt/frames/rr24.png</texture>
		</control>
		<control type="grouplist" id="9000">
			<left>30</left>
			<top>270</top>
			<width>400</width>
			<height>520</height>
			<orientation>vertical</orientation>
			<itemgap>0</itemgap>
			<onright>5000</onright>
			<onup>101</onup>
			<ondown>9010</ondown>
			<onleft>noop</onleft>
			<defaultcontrol>9002</defaultcontrol>
{rail}		</control>
		<control type="group">
			<left>36</left>
			<bottom>36</bottom>
			<width>64</width>
			<height>64</height>
			<control type="button" id="9010">
				<texturefocus colordiffuse="accent">trakt/frames/circle.png</texturefocus>
				<texturenofocus colordiffuse="surface">trakt/frames/circle.png</texturenofocus>
				<label></label>
				<onclick>ActivateWindow(ShutdownMenu)</onclick>
				<onup>9007</onup>
				<ondown>noop</ondown>
				<onleft>noop</onleft>
				<onright>5000</onright>
			</control>
			<control type="image">
				<left>16</left>
				<top>16</top>
				<width>32</width>
				<height>32</height>
				<texture colordiffuse="text_hi">trakt/icons/power.png</texture>
			</control>
		</control>
	</controls>
</window>
"""
    with open(os.path.join(SKIN, "xml", "Home.xml"), "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)
    variables = "".join(row_path_variable(*r) for r in ROWS)
    # Window-level include for VideoFullScreen.xml (see ROWS_ACTIVE).
    pause = ["ClearProperty(trakt_rows_during_playback,home)"]
    pause += [f"CancelAlarm(trakt_rows_wave{w},true)" for w in range(1, LAST_WAVE + 1)]
    pause += [f"ClearProperty({loaded_prop(m)},home)" for m in MODE_EXP]
    pause += [f"ClearProperty({WAITING_PROP},home)"]
    pause += ["ClearProperty(trakt_rows_wave,home)"]
    pause_xml = "".join(f"\t\t<onload>{a}</onload>\n" for a in pause)
    with open(os.path.join(SKIN, "xml", "Includes_HomeRows.xml"), "w", encoding="utf-8", newline="\n") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                "<!-- GENERATED by tools/build_home.py - edit the generator, not this file. -->\n"
                "<includes>\n"
                "\t<!-- Elementum home rows load only while no media plays, or when Home was opened during playback. -->\n"
                + "".join(f'\t<expression name="{n}">{x}</expression>\n' for n, x in row_expressions().items()) +
                "\t<!-- Full-screen video: stop the home rows until Home opens again (it then reloads them in waves). -->\n"
                f'\t<include name="TraktRowsPause">\n{pause_xml}\t</include>\n'
                f"{variables}</includes>\n")
    write_timers()
    print("Home.xml written:", len(ROWS), "rows")


if __name__ == "__main__":
    build()
