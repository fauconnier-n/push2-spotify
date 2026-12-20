"""Spotify mode for Ableton Push 2."""
__version__ = "0.1.0"

try:  # Spotify's image CDNs need certificates that are in the Windows store but not in certifi's bundle
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass
