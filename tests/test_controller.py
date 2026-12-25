import unittest
from unittest.mock import Mock, patch
import controller as c

class Automation(unittest.TestCase):
    def test_choices(self):
        self.assertEqual(c.presets({}),[('multi',True),('game',True)])
        self.assertEqual(c.presets({'auto_game':False}),[('multi',True)])
        self.assertEqual(c.presets({'auto_multi':False,'auto_game':False}),[])

    def worker(self):
        return c.RfcommWorker(*[Mock() for _ in range(10)])

    def test_reconnect(self):
        w=self.worker()
        w.session=Mock(side_effect=[ConnectionError(),True,False,KeyboardInterrupt()])
        w.retry=Mock()
        with patch.object(c,'connected_s40',side_effect=[None,'a','a','a',None,'a']), \
             patch.object(c.system,'load_config',return_value={}),patch.object(c.socket,'socket'), \
             self.assertRaises(KeyboardInterrupt):
            w.run()
        self.assertEqual(w.arrival.call_count,2)

    def test_readback(self):
        w=self.worker()
        w.multi_request=(16,True)
        w.receive(bytes.fromhex('aabbcc000800020011ddeeff'))
        w.report.assert_not_called()
        w.receive(bytes.fromhex('aabbcc000800020010ddeeff'))
        w.report.assert_called_once_with('multi',True,True)
        w.receive(bytes.fromhex('aabbcc000900230012020900020a01020b01020c01020f00021000021101021202021300021401021500ddeeff'))
        w.report.assert_called_with('game',True,True)
        self.assertEqual(w.report.call_count,2)
        w.on_batt.assert_not_called()

