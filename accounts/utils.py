import math
import re
from urllib.parse import parse_qs, urlparse


def _valid_coords(lat, lng):
    return -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0


def extract_coordinates_from_map_link(url):
    """
    Extract (latitude, longitude) from common Google Maps, OpenStreetMap, or Apple Maps URLs.
    Returns (float, float) or None if coordinates cannot be parsed.
    """
    if not url:
        return None
    text = url.strip()

    # 1. Google Maps @lat,lng (e.g. /@10.3157,123.8854,17z)
    m = re.search(r'@(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)', text)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        if _valid_coords(lat, lng):
            return (lat, lng)

    # 2. Google Maps !3dlat!4dlng
    m = re.search(r'!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)', text)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        if _valid_coords(lat, lng):
            return (lat, lng)

    # 3. OpenStreetMap #map=zoom/lat/lng
    m = re.search(r'#map=\d+/(-?\d+(?:\.\d+)?)/(-?\d+(?:\.\d+)?)', text)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        if _valid_coords(lat, lng):
            return (lat, lng)

    # 4. Query parameters: ?q=lat,lng, ?ll=lat,lng, ?query=lat,lng, or mlat=...&mlon=...
    parsed = urlparse(text)
    qs = parse_qs(parsed.query)
    for key in ('q', 'll', 'query', 'center'):
        if key in qs:
            m = re.match(r'^\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\s*$', qs[key][0])
            if m:
                lat, lng = float(m.group(1)), float(m.group(2))
                if _valid_coords(lat, lng):
                    return (lat, lng)

    if 'mlat' in qs and 'mlon' in qs:
        try:
            lat, lng = float(qs['mlat'][0]), float(qs['mlon'][0])
            if _valid_coords(lat, lng):
                return (lat, lng)
        except ValueError:
            pass

    return None


def haversine_meters(lat1, lng1, lat2, lng2):
    """Return great-circle distance in meters between two (lat, lng) points."""
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return round(r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)), 2)
