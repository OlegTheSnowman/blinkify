# Blinkify

I wanted to play Spotify without fighting its web interface, so I made Blinkify. It's a plain Windows app with real buttons, real lists and keyboard shortcuts for everything, and it works well with NVDA and other screen readers. It doesn't need the Spotify app or a browser tab either. The sound comes from Spotify's own Web Playback SDK running in a hidden window inside Blinkify, and everything else goes through Spotify's official Web API, so nothing here bends their rules. One catch: Spotify only lets Premium accounts control playback from apps like this.

## What it does

**Plays music by itself.** Blinkify shows up as a device called "Blinkify" in your Spotify device list. You can still send playback to your phone or a speaker from the Devices tab whenever you like.

**Search.** Tracks, artists, albums, playlists, podcasts, episodes and audiobooks. Pick one type, or search everything and get the top few of each. Change the type, or type a year (like 2020 or 1990-1999) or a genre, and the results update on their own, so you never retype your search. A genre finds tracks and artists even without any words. Paste a Spotify link instead of words and it opens whatever the link points to.

**Your library.** Playlists, liked songs, saved albums, artists you follow, podcasts, saved episodes, audiobooks, your top tracks and artists, and what you played recently.

**Podcasts and audiobooks.** Each episode and chapter says how much of it you've heard. Press Enter and it goes on from there, also when you started it on your phone. Alt+Enter tells you what an episode is about, and works on albums, playlists and everything else too.

**New releases and your mixes.** Both are in the Library. New releases has the albums of the last two weeks, by the artists you follow and play most or by everybody. Your mixes are new every day: each one starts from a song you like and mixes similar music with your own favourites.

**Playlist editing.** Make new playlists, rename them, change the description and cover, add songs, remove them and move them around. If you delete a song by accident, Ctrl+Z puts it back.

**Smooth sound.** On the built-in player, pausing, seeking and skipping fade instead of cutting, and each track fades out into the next (4 seconds by default, changeable in Settings). It's a fade rather than a true overlapping crossfade, because Spotify's player for apps only plays one stream at a time.

**Blinkify Radio.** Press Ctrl+Shift+Enter on any song and Blinkify builds a mix of similar music. When an album or playlist you started runs out, it keeps going with more of the same feel (you can switch that off in Settings). Spotify doesn't give apps its recommendations anymore, so Blinkify rebuilds the idea from what's left. It looks for public playlists that hold the song or match its theme, counts which songs keep turning up with it, and mixes in the genre and your own top tracks. Christmas songs lead to more Christmas songs, lo-fi to more lo-fi. It skips what you heard recently and never plays one artist on loop.

**Lyrics.** Ctrl+6 shows the words of the song that's playing and keeps up as songs change. It's a normal text field, so you read it with the arrow keys. Many lyrics come with times: then Ctrl+6 puts you on the line being sung, and Enter on any line plays the song from there. Ctrl+Y shows the lyrics of a song in a list without playing it. Spotify doesn't give apps its lyrics, so they come from [LRCLIB](https://lrclib.net), or [lyrics.ovh](https://lyrics.ovh) when LRCLIB has nothing. Blinkify sends them the song's title, artist, album and length, only while the Lyrics tab is open, and never saves the lyrics. Some songs have none.

**Queue and devices.** See what's coming up, add to the queue, and move playback between devices.

**Updates itself.** When a new version is out on GitHub, Blinkify asks if you want it, downloads it and restarts. Your settings stay put.

## Getting it running

Download Blinkify-win64.zip from the Releases page and unzip it anywhere you like, a USB stick included. Then run Blinkify.exe. It's portable: whatever it saves goes in a data folder next to the exe, and nothing goes into the registry.

The first time, Blinkify asks you to make a free app on the Spotify developer dashboard. That sounds worse than it is: you click a button, make the app, then paste back one code. The dialog walks you through it. You add the redirect URI `http://127.0.0.1:8754/callback`, tick Web API and Web Playback SDK, and copy the Client ID into Blinkify. Your browser opens once for the Spotify sign-in, and after that Blinkify remembers you.

Microsoft Edge WebView2 needs to be installed for the built-in player. Windows 10 and 11 almost always have it already. If yours doesn't, Blinkify tells you, and you can still play on your other devices.

## Keyboard

| Keys | What they do |
| --- | --- |
| Ctrl+1 to Ctrl+6 | Now playing, Search, Library, Queue, Devices, Lyrics |
| Ctrl+L | Jump to the search box |
| Escape | Play or pause |
| Alt+Right, Alt+Left | Next track, previous track |
| Alt+Shift+Right, Alt+Shift+Left | Seek forward, seek back |
| Alt+Up, Alt+Down | Volume up, volume down |
| Ctrl+H | Shuffle on or off |
| Ctrl+R | Repeat: off, all, one |
| Ctrl+G | Go to a time, like 1:30 |
| Ctrl+I | Say what's playing |
| Ctrl+Shift+S | Save or remove the current track |
| Ctrl+Shift+L | Add the current track to a playlist |
| Ctrl+Shift+D | Play on this computer |
| Enter | Open an album, artist or playlist, or play a track |
| Ctrl+Enter | Play an album, artist, playlist or podcast without opening it |
| Backspace | Go back |
| Ctrl+Q | Add to the queue |
| Ctrl+S | Save or remove from your library, follow or unfollow |
| Ctrl+Shift+Enter | Start Blinkify Radio from a song |
| Ctrl+Y | Lyrics of the selected song |
| Enter in the lyrics | Play the song from that line |
| Ctrl+Plus, Ctrl+Minus in the lyrics | Bigger or smaller text |
| Ctrl+Shift+A | Add to a playlist |
| Ctrl+Shift+R | Go to the artist |
| Ctrl+Shift+M | Go to the album or podcast |
| Ctrl+Shift+C | Copy the Spotify link |
| Alt+Enter | Details of the selected row |
| Applications key | Every action for the selected row |
| Delete | Remove a song from your own playlist |
| Ctrl+Z | Put the removed song back |
| Ctrl+Shift+Up, Ctrl+Shift+Down | Move a song within your playlist |
| Ctrl+N | New playlist |
| F5 | Refresh |
| F1 | The full shortcut list |

Blinkify speaks short confirmations through your screen reader only while it's the window you're in. Minimized or in the background, it stays quiet. The play, next and previous media keys work even while Blinkify sits in the background. If another app needs them, you can switch that off in Settings.

## What it can't do

In 2026 Spotify cut a few things from the API for personal apps. Blinkify can't show artist top tracks, browse categories, other people's profiles or Spotify's own recommendations, and it can't download for offline listening. For an artist's popular tracks it runs a search instead, which gets surprisingly close, and Blinkify Radio and your mixes stand in for recommendations.

## Running from source

You need Python 3.12 or newer. Run `pip install -r requirements.txt`, then `python -m blinkify`. From source, settings go to `%APPDATA%\Blinkify` rather than a data folder. `python build.py` builds the portable app and the release zip.

## Tests

`python tests/test_lyrics.py` checks how lyrics are matched and timed, without a network. `python tests/test_offline.py` checks the Spotify client and the sign-in against faked answers. `python tests/run_hidden.py tests/ui_smoke.py` opens the whole window on a separate hidden desktop and clicks through the main actions with a fake Spotify. You won't see any windows, and your screen reader won't announce anything. The built-in player can't start on a hidden desktop, so test that one in a normal session. `python tests/live_check.py` makes read-only calls to the real Spotify with your saved sign-in, and tells you if any of them fail.
