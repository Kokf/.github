import json
import unittest
from unittest.mock import patch

import enable_sponsors as app


def page(items, next_page=False):
    return {"viewer": {"login": "Kokf", "databaseId": app.ACCOUNT, "repositories": {
        "nodes": items, "pageInfo": {"hasNextPage": next_page, "endCursor": "next"}
    }}}


def repo(key, **kwargs):
    return dict({
        "id": key, "owner": {"login": "Kokf"}, "createdAt": "2026-12-14T00:00:00Z",
        "hasSponsorshipsEnabled": False, "viewerPermission": "ADMIN",
        "isDisabled": False, "isArchived": False, "fundingLinks": [app.LINK],
    }, **kwargs)


class Check(unittest.TestCase):
    def setUp(self):
        self.history = json.dumps([app.marker("migrated")])
        mock_api = patch.object(app, "api", side_effect=self.state)
        self.addCleanup(mock_api.stop)
        mock_api.start()

    def state(self, endpoint, *args):
        self.assertEqual(endpoint, app.STATE)
        if args:
            self.assertEqual(args[:3], ("-X", "PATCH", "-f"))
            self.history = args[3].removeprefix("value=")
        return {"value": self.history}

    def test_filter_and_manual_opt_out(self):
        items = [
            repo("migrated"), repo("new"), repo("on", hasSponsorshipsEnabled=True),
            repo("other", owner={"login": "other"}), repo("arch", isArchived=True),
            repo("read", viewerPermission="READ"), repo("disabled", isDisabled=True),
            repo("custom", fundingLinks=[{"platform": "CUSTOM", "url": "https://example.org"}]),
            repo("before", createdAt="2026-12-10T01:00:00Z"),
        ]
        with patch.object(app, "graphql", return_value=page(items)), patch.object(app, "enable") as update:
            self.assertEqual(app.sync(), 0)
            items[2]["hasSponsorshipsEnabled"] = False
            self.assertEqual(app.sync(), 0)
            update.assert_called_once_with("new")

    def test_delay_and_retry(self):
        item = repo("new", fundingLinks=[])
        with patch.object(app, "graphql", return_value=page([item])), \
                patch.object(app, "enable", side_effect=[RuntimeError(), None]) as update:
            self.assertEqual(app.sync(), 0)
            update.assert_not_called()
            item["fundingLinks"] = [app.LINK]
            self.assertEqual(app.sync(), 1)
            self.assertEqual(app.sync(), 0)
            self.assertEqual(update.call_count, 2)

    def test_invalid_state(self):
        self.history = '["invalid"]'
        with self.assertRaises(RuntimeError):
            app.sync()

    def test_other_account(self):
        data = page([repo("a")])
        data["viewer"]["databaseId"] = 1
        with patch.object(app, "graphql", return_value=data), self.assertRaises(RuntimeError):
            app.sync()

    def test_pagination(self):
        pages = [page([repo("a")], True), page([repo("b")])]
        with patch.object(app, "graphql", side_effect=pages) as api:
            self.assertEqual([r["id"] for r in app.repositories()], ["a", "b"])
            api.assert_called_with(app.LIST, after="next")

    def test_update_confirmation(self):
        response = {"updateRepository": {"repository": repo("a", hasSponsorshipsEnabled=True)}}
        with patch.object(app, "graphql", return_value=response) as api:
            app.enable("a")
            api.assert_called_once_with(app.ENABLE, id="a")
            with self.assertRaises(RuntimeError):
                app.enable("b")
