#!/usr/bin/env python3
"""Grab public-domain film posters from Wikipedia for the demo library grid.

Every title here is pre-1930 US public domain, so the poster art is free to
show. Writes 400px-wide JPEGs into screenshots/demo-posters/ and prints a JSON
manifest the demo page embeds.
"""
import json
import os
import urllib.parse
import urllib.request

FILMS = [
    ("The Cabinet of Dr. Caligari", 1920, "The Cabinet of Dr. Caligari"),
    ("Nosferatu", 1922, "Nosferatu"),
    ("Haxan", 1922, "Häxan"),
    ("The Phantom Carriage", 1921, "The Phantom Carriage"),
    ("Sherlock Jr.", 1924, "Sherlock Jr."),
    ("He Who Gets Slapped", 1924, "He Who Gets Slapped"),
    ("Battleship Potemkin", 1925, "Battleship Potemkin"),
    ("The Gold Rush", 1925, "The Gold Rush"),
    ("The General", 1926, "The General (1926 film)"),
    ("3 Bad Men", 1926, "3 Bad Men"),
    ("The Adventures of Prince Achmed", 1926, "The Adventures of Prince Achmed"),
    ("Sunrise: A Song of Two Humans", 1927, "Sunrise: A Song of Two Humans"),
    ("The Passion of Joan of Arc", 1928, "The Passion of Joan of Arc"),
    ("Four Sons", 1928, "Four Sons"),
    ("Steamboat Willie", 1928, "Steamboat Willie"),
    ("Man with a Movie Camera", 1929, "Man with a Movie Camera"),
    ("Un Chien Andalou", 1929, "Un Chien Andalou"),
    ("Salute", 1929, "Salute (film)"),
]

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "screenshots", "demo-posters")
os.makedirs(OUT, exist_ok=True)


def thumb(title):
    api = ("https://en.wikipedia.org/api/rest_v1/page/summary/"
           + urllib.parse.quote(title.replace(" ", "_")))
    req = urllib.request.Request(api, headers={"User-Agent": "scenester-readme/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return (d.get("thumbnail") or {}).get("source") or (d.get("originalimage") or {}).get("source")


manifest = []
for name, year, wiki in FILMS:
    slug = name.lower().replace(":", "").replace(".", "").replace(" ", "-")
    slug = "".join(c for c in slug if c.isalnum() or c == "-")[:40]
    path = os.path.join(OUT, slug + ".jpg")
    try:
        if not os.path.exists(path):
            url = thumb(wiki)
            if not url:
                print("!! no image for", name)
                continue
            req = urllib.request.Request(url, headers={"User-Agent": "scenester-readme/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as fh:
                fh.write(r.read())
        manifest.append({"title": name, "year": year, "poster": "demo-posters/" + slug + ".jpg"})
        print("ok  %-34s %s" % (name, os.path.getsize(path) // 1024))
    except Exception as e:
        print("!! %-34s %s" % (name, e))

with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, indent=1, ensure_ascii=False)
print("\n%d posters -> %s" % (len(manifest), OUT))
