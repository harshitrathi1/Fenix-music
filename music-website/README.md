# Fenix Music Website

A responsive, browser-based music player built with plain HTML, CSS and JavaScript. No custom backend and no API key are required.

## Project structure

```
music-website/
├── index.html
├── style.css
├── script.js
└── README.md
```

## Run locally

1. Download or clone this repository.
2. Open `music-website/index.html` in a modern browser.
3. Connect to the internet to load the sample audio and web fonts.

## Audio sources

The starter playlist uses public SoundHelix sample MP3 URLs for demonstration. These are sample tracks, not a searchable catalogue of commercial songs. To add music you have permission to stream, add an item to the `tracks` array in `script.js` with a direct MP3/OGG URL.

A third-party music catalogue cannot be discovered or streamed automatically without a supported API, licensed feed, or manually supplied direct audio URLs. Do not hotlink copyrighted music without permission.

## Features

- Responsive dark music dashboard
- Search by title, artist, or mood
- Mood filters
- Play, pause, next, previous, shuffle, repeat
- Seek bar and volume control
- Like button and locally-created playlist labels

## Deployment

For GitHub Pages, configure Pages to publish from the `main` branch and use `/music-website` as the site path only if your Pages setup supports that directory as the publishing root. Alternatively, move/copy these static files to the repository root or deploy this folder with a static host.

No Java runtime is needed: this is a static website.