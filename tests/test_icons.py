import unittest
from unittest.mock import patch
from uuid import uuid4

from valshop.icons import build_lookup, load_lookup
from valshop.render import render


class IssueImageTests(unittest.TestCase):
    def setUp(self):
        self.skin, self.level, self.chroma = [str(uuid4()) for _ in range(3)]
        self.icon = f"https://media.valorant-api.com/weaponskinlevels/{self.level}/displayicon.png"
        self.source = f"https://game.gtimg.cn/images/val/WeaponSkins/{self.chroma.upper()}.png"
        self.entry = dict(uuid=self.skin, displayName="示例 幻影", displayIcon=None,
                          levels=[dict(uuid=self.level, displayIcon=self.icon)], chromas=[dict(uuid=self.chroma)])

    def test_identifiers_and_unique_name(self):
        lookup = build_lookup([self.entry])
        for item in ({"goods_id": self.skin}, {"goods_id": self.level.upper()},
                     {"goods_pic": self.source}, {"goods_name": "示例　幻影"}):
            self.assertEqual(lookup(item), self.icon)

    def test_ambiguous_name_and_untrusted_url(self):
        other = str(uuid4())
        lookup = build_lookup([self.entry, dict(uuid=other, displayName="示例幻影",
                              displayIcon=f"https://media.valorant-api.com/weaponskins/{other}/displayicon.png")])
        self.assertIsNone(lookup({"goods_name": "示例幻影"}))
        self.assertEqual(lookup({"goods_name": "示例幻影", "goods_id": self.skin}), self.icon)
        self.assertIsNone(build_lookup([dict(uuid=other, displayIcon="https://example.invalid/icon.png")])(
            {"goods_id": other}))

    def test_fallback_without_losing_the_issue(self):
        item = dict(goods_name="示例 幻影", goods_pic=self.source, rmb_price="1")
        sample = dict(data=[dict(key="dailystore", list=[item])])
        with patch("valshop.icons.urlopen", side_effect=TimeoutError()):
            self.assertIsNone(load_lookup())
        for lookup, image in ((None, self.source), (build_lookup([]), self.source),
                              (build_lookup([self.entry]), self.icon)):
            _, body = render(sample, "2099-01-01", "owner", "full", "", icon_lookup=lookup)
            self.assertIn(image, body)
            self.assertIn("1 点券", body)
