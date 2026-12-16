"""Exercise the same connection grouping used by Home and Traffic, offline."""
import unittest

from netcheck.behavior import service_for, service_for_ip
from netcheck.traffic import category_of
from netcheck.views import live_tops


class TopAppsTests(unittest.TestCase):
    def test_products_on_shared_domains(self):
        for service, hosts in {
            "YouTube": ["R1.GOOGLEVIDEO.COM.", "music.youtube.com", "youtubei.googleapis.com",
                        "youtu.be", "www.youtube-nocookie.com", "yt3.googleusercontent.com"],
            "Google": ["play.googleapis.com", "mail.google.com", "example-in-f1.1e100.net"],
            "Instagram": ["i.instagram.com", "instagram-p3-shv-x.fbcdn.net",
                          "edge-ig-dgw-shv-x.facebook.com", "edgeray-instagram-shv-x.facebook.com"],
            "WhatsApp": ["web.whatsapp.com", "whatsapp-chatd-msgr-mini-edge-shv-x.facebook.com",
                         "edgeray-wa-wasp-shv-x.facebook.com", "whatsapp-cdn-shv-x.fbcdn.net"],
            "Facebook": ["www.facebook.com", "fb.com", "edge-fblite-tcp-p1-shv-x.facebook.com"],
            "Meta": ["edge-sonar-mini-shv-x.fbcdn.net", "edge-turnservice-shv-x.facebook.com", "tfbnw.net"],
        }.items():
            for host in hosts:
                self.assertEqual(service_for(host), service, host)
        self.assertEqual(service_for("instagram-p3.fbcdn.net.example.org"), "example.org")
        self.assertEqual(service_for("notinstagram.fbcdn.net"), "Meta")
        self.assertEqual(service_for_ip("142.250.10.1"), "Google")
        self.assertEqual(service_for_ip("157.240.10.1"), "Meta")

    def test_each_connection_counted_once_and_each_device_once_per_app(self):
        def rows(*hosts):
            return [{"service": service_for(h), "bytes": 10} for h in hosts]

        live = {"a": rows("google.com", "youtube.com", "ytimg.com", "facebook.com", "instagram.com",
                          "whatsapp.net", "fbcdn.net"), "b": rows("googlevideo.com", "instagram.com")}
        apps = {r["service"]: r for r in live_tops([], live, {"a": "A", "b": "B"})["apps"]}
        self.assertEqual(set(apps), {"Google", "YouTube", "Facebook", "Instagram", "WhatsApp", "Meta"})
        self.assertEqual(apps["YouTube"]["devices"], 2)
        self.assertEqual(apps["YouTube"]["conns"], 3)
        self.assertEqual(apps["Facebook"]["device_names"], ["A"])
        self.assertEqual(sum(a["bytes"] for a in apps.values()), 90)

    def test_new_and_historical_labels_keep_their_categories(self):
        for name in ["Google", "Google (incl. YouTube)"]:
            self.assertEqual(category_of(name, "web (HTTPS)"), "Google, Apple & Microsoft")
        for name in ["Facebook", "Meta", "Instagram", "Meta (Facebook, Instagram, WhatsApp)"]:
            self.assertEqual(category_of(name, "web (HTTPS)"), "Social")
        self.assertEqual(category_of("WhatsApp", "web (HTTPS)"), "Messaging & calls")
        self.assertEqual(category_of("YouTube", "web (HTTPS)"), "Video & music")
