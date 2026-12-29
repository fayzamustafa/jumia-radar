import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent / 'jumia_round.py'
spec = importlib.util.spec_from_file_location('jumia_round_under_test', SOURCE)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class StockCheckTests(unittest.TestCase):
    def check_html(self, html):
        with patch.object(app, 'fetch', return_value=(html, None)):
            return app.product_in_stock('https://example.invalid/product')

    def test_disabled_attribute_rejects_jumia_add_button_markup(self):
        html = '<button id="add-to-cart" class="add btn -fw" disabled="">تم البيع بالكامل</button>'
        in_stock, reason = self.check_html(html)
        self.assertFalse(in_stock)
        self.assertIn('معطّل', reason)

    def test_button_unavailable_text_rejects_even_without_disabled_attribute(self):
        html = '<button id="add-to-cart" class="add btn -fw">المنتج غير متوفر</button>'
        in_stock, reason = self.check_html(html)
        self.assertFalse(in_stock)
        self.assertIn('نص الزرار', reason)

    def test_page_unavailable_text_rejects_diacritics_and_spacing_variants(self):
        html = '<main><p>لا   يتوفر المنتج حَالِيًّا</p><button id="add-to-cart" class="add btn -fw">إضافة للسلة</button></main>'
        in_stock, reason = self.check_html(html)
        self.assertFalse(in_stock)
        self.assertIn('نص الصفحة', reason)

    def test_out_of_stock_page_phrase_rejects(self):
        html = '<main><p>لقد نفذ المخزون حاليًا</p><button id="add-to-cart" class="add btn -fw">إضافة للسلة</button></main>'
        in_stock, _ = self.check_html(html)
        self.assertFalse(in_stock)

    def test_missing_add_to_cart_rejects(self):
        in_stock, reason = self.check_html('<main><p>Product page</p></main>')
        self.assertFalse(in_stock)
        self.assertIn('مفيش زرار', reason)

    def test_enabled_add_button_still_passes(self):
        html = '<button id="add-to-cart" class="add btn -fw">أضف إلى السلة</button>'
        self.assertEqual(self.check_html(html), (True, ''))


class OfferMessageTests(unittest.TestCase):
    def test_caption_and_button_both_include_same_affiliate_link(self):
        link = "https://example.invalid/item?affiliate=1"
        caption, fallback_caption, reply_markup = app.build_offer_message(
            "Shoe", "250", 40, link
        )
        self.assertIn(f"🔗 الرابط:\n{link}", caption)
        self.assertEqual(fallback_caption, caption)
        self.assertEqual(
            reply_markup["inline_keyboard"][0][0],
            {"text": "شوف العرض على جوميا", "url": link},
        )


class PersistentQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / 'queue.json')
        self.channel = {'id': 'channel', 'label': 'channel', 'ok': True}
        self.group = {'id': 'group', 'label': 'group', 'ok': True}

    def tearDown(self):
        self.temp.cleanup()

    def test_queue_survives_runs_and_flushes_when_due(self):
        first_run = app.PersistentChannelQueue(self.channel, self.path)
        with patch.object(app.time, 'time', return_value=1000.0):
            first_run.enqueue('photo', 'caption', 180, group_sent_at=1000.0)
        self.assertEqual(json.loads(Path(self.path).read_text())['items'][0]['due_at'], 1180.0)

        calls = []
        with patch.object(app, '_send_photo_to_target', side_effect=lambda *args: calls.append(args) or True):
            first_run.flush_due(now=1179.999)
            self.assertEqual(calls, [])
            later_run = app.PersistentChannelQueue(self.channel, self.path)
            later_run.flush_due(now=1180.0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], ('photo', 'caption'))
        self.assertEqual(json.loads(Path(self.path).read_text())['items'], [])

    def test_failed_channel_send_is_retained_for_later_run(self):
        first_run = app.PersistentChannelQueue(self.channel, self.path)
        first_run.enqueue('photo', 'caption', 180, group_sent_at=1000.0)
        with patch.object(app, '_send_photo_to_target', return_value=False):
            first_run.flush_due(now=1180.0)
        later_run = app.PersistentChannelQueue(self.channel, self.path)
        self.assertEqual(len(later_run.pending), 1)
        with patch.object(app, '_send_photo_to_target', return_value=True):
            later_run.flush_due(now=1181.0)
        self.assertEqual(json.loads(Path(self.path).read_text())['items'], [])

    def test_button_copy_queues_same_caption_and_markup_for_channel(self):
        queue = app.PersistentChannelQueue(self.channel, self.path)
        app.CHAT_TARGETS = [self.group, self.channel]
        app.CHANNEL_QUEUE = queue
        app.DRY_RUN = False
        caption = "offer without link"
        fallback = "offer with link"
        markup = {"inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": "https://example.invalid/item"}]]}
        with patch.object(app, "_send_photo_with_button_fallback", return_value=(True, True)) as send, patch.object(app.time, "time", return_value=3000.0):
            self.assertTrue(app.send_telegram("photo", caption, fallback_caption=fallback, reply_markup=markup))
        send.assert_called_once_with(self.group, "photo", caption, fallback, markup)
        item = json.loads(Path(self.path).read_text())["items"][0]
        self.assertEqual(item["caption"], caption)
        self.assertEqual(item["fallback_caption"], fallback)
        self.assertEqual(item["reply_markup"], markup)

    def test_button_failure_falls_back_and_queues_legacy_caption(self):
        queue = app.PersistentChannelQueue(self.channel, self.path)
        app.CHAT_TARGETS = [self.group, self.channel]
        app.CHANNEL_QUEUE = queue
        app.DRY_RUN = False
        caption = "offer without link"
        fallback = "offer with link"
        markup = {"inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": "https://example.invalid/item"}]]}
        with patch.object(app, "_send_photo_with_button_fallback", return_value=(True, False)) as send:
            self.assertTrue(app.send_telegram("photo", caption, fallback_caption=fallback, reply_markup=markup))
        send.assert_called_once_with(self.group, "photo", caption, fallback, markup)
        item = json.loads(Path(self.path).read_text())["items"][0]
        self.assertEqual(item["caption"], fallback)
        self.assertNotIn("reply_markup", item)

    def test_queued_button_copy_uses_fallback_if_button_send_fails(self):
        queue = app.PersistentChannelQueue(self.channel, self.path)
        markup = {"inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": "https://example.invalid/item"}]]}
        queue.enqueue("photo", "button caption", 0, group_sent_at=1000.0, reply_markup=markup, fallback_caption="legacy caption")
        with patch.object(app, "_send_photo_with_button_fallback", return_value=(True, False)) as send:
            self.assertEqual(queue.flush_due(now=1000.0), 1)
        send.assert_called_once_with(self.channel, "photo", "button caption", "legacy caption", markup)
        self.assertEqual(json.loads(Path(self.path).read_text())["items"], [])

    def test_send_photo_payload_includes_inline_keyboard_and_validates_response(self):
        target = self.group
        markup = {"inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": "https://example.invalid/item"}]]}
        class Response:
            status_code = 200
            def json(self):
                return {"result": {"reply_markup": markup}}
        with patch.object(app.requests, "post", return_value=Response()) as post, patch.object(app.time, "sleep"):
            self.assertTrue(app._send_photo_to_target(target, "photo", "caption", reply_markup=markup))
        payload = post.call_args.kwargs["data"]
        self.assertEqual(json.loads(payload["reply_markup"]), markup)
        self.assertEqual(payload["caption"], "caption")

    def test_button_send_without_confirmed_markup_returns_failure(self):
        class Response:
            status_code = 200
            def json(self):
                return {"result": {}}
        markup = {"inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": "https://example.invalid/item"}]]}
        with patch.object(app.requests, "post", return_value=Response()), patch.object(app.time, "sleep"):
            self.assertFalse(app._send_photo_to_target(self.group, "photo", "caption", reply_markup=markup))

    def test_group_success_queues_channel_copy_for_180_seconds(self):
        queue = app.PersistentChannelQueue(self.channel, self.path)
        app.CHAT_TARGETS = [self.group, self.channel]
        app.CHANNEL_QUEUE = queue
        app.DRY_RUN = False
        with patch.object(app, '_send_photo_to_target', return_value=True) as send, patch.object(app.time, 'time', return_value=2000.0):
            self.assertTrue(app.send_telegram('photo', 'caption'))
        send.assert_called_once_with(self.group, 'photo', 'caption')
        item = json.loads(Path(self.path).read_text())['items'][0]
        self.assertEqual(item['group_sent_at'], 2000.0)
        self.assertEqual(item['due_at'], 2180.0)

    def test_group_failure_keeps_immediate_channel_fallback(self):
        queue = app.PersistentChannelQueue(self.channel, self.path)
        app.CHAT_TARGETS = [self.group, self.channel]
        app.CHANNEL_QUEUE = queue
        app.DRY_RUN = False
        with patch.object(app, '_send_photo_to_target', side_effect=[False, True]) as send:
            self.assertTrue(app.send_telegram('photo', 'caption'))
        self.assertEqual(send.call_args_list[0].args, (self.group, 'photo', 'caption'))
        self.assertEqual(send.call_args_list[1].args, (self.channel, 'photo', 'caption'))
        self.assertEqual(json.loads(Path(self.path).read_text())['items'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
