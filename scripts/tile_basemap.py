# -*- coding: utf-8 -*-
"""
tile_basemap.py

Fetches and stitches Esri World Imagery tiles into an RGB image array
for any bounding box in EPSG:3857 (Web Mercator).
Includes local disk caching to prevent redundant downloads.
"""

import os
import math
import urllib.request
import numpy as np
from PIL import Image

CACHE_DIR = os.path.abspath("tile_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)

def num2deg(xtile, ytile, zoom):
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return (lat_deg, lon_deg)

def to_webmercator(lon, lat):
    x = lon * 20037508.34 / 180.0
    y = math.log(math.tan((90.0 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    y = y * 20037508.34 / 180.0
    return x, y

def to_wgs84(x, y):
    lon = (x / 20037508.34) * 180.0
    lat = (y / 20037508.34) * 180.0
    lat = 180.0 / math.pi * (2.0 * math.atan(math.exp(lat * math.pi / 180.0)) - math.pi / 2.0)
    return lon, lat

def fetch_tile(zoom, x, y):
    tile_file = os.path.join(CACHE_DIR, f"{zoom}_{x}_{y}.jpg")
    if os.path.exists(tile_file):
        try:
            return Image.open(tile_file).convert("RGB")
        except Exception:
            pass

    url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zoom}/{y}/{x}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read()
            with open(tile_file, "wb") as f:
                f.write(data)
            return Image.open(tile_file).convert("RGB")
    except Exception as e:
        # Return fallback neutral earth tone if tile fetch fails
        img = Image.new("RGB", (256, 256), color=(205, 195, 175))
        return img

def get_basemap_extent(minx, miny, maxx, maxy, zoom=13):
    """
    Given an extent in EPSG:3857, downloads the tile grid and returns:
    (stitched_rgb_array, (actual_minx, actual_maxx, actual_miny, actual_maxy))
    """
    min_lon, min_lat = to_wgs84(minx, miny)
    max_lon, max_lat = to_wgs84(maxx, maxy)

    x0, y0 = deg2num(max_lat, min_lon, zoom)
    x1, y1 = deg2num(min_lat, max_lon, zoom)

    xmin_t, xmax_t = min(x0, x1), max(x0, x1)
    ymin_t, ymax_t = min(y0, y1), max(y0, y1)

    width_tiles = xmax_t - xmin_t + 1
    height_tiles = ymax_t - ymin_t + 1

    # Cap tiles to reasonable resolution (max 8x8 tiles = 2048x2048 px)
    if width_tiles * height_tiles > 64 and zoom > 11:
        return get_basemap_extent(minx, miny, maxx, maxy, zoom=zoom-1)

    canvas = Image.new("RGB", (width_tiles * 256, height_tiles * 256))

    for xi, x in enumerate(range(xmin_t, xmax_t + 1)):
        for yi, y in enumerate(range(ymin_t, ymax_t + 1)):
            tile_img = fetch_tile(zoom, x, y)
            canvas.paste(tile_img, (xi * 256, yi * 256))

    # Calculate actual bounds of stitched canvas in EPSG:3857
    top_lat, left_lon = num2deg(xmin_t, ymin_t, zoom)
    bottom_lat, right_lon = num2deg(xmax_t + 1, ymax_t + 1, zoom)

    act_minx, act_maxy = to_webmercator(left_lon, top_lat)
    act_maxx, act_miny = to_webmercator(right_lon, bottom_lat)

    return np.array(canvas), (act_minx, act_maxx, act_miny, act_maxy)
