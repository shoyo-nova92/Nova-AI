"""Session attachment must reuse user tabs without silently launching profiles."""
import os
import unittest
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
import browser_agent as agent


class BrowserSessionTests(unittest.TestCase):
    def setUp(self):
        self.saved={key:getattr(agent,key) for key in ('_context','_page','_browser','_playwright','_channel','_session_mode')}
        agent._context=agent._page=agent._browser=None
        agent._playwright=SimpleNamespace(chromium=Mock())

    def tearDown(self):
        for key,value in self.saved.items(): setattr(agent,key,value)

    @patch.dict(os.environ, {'NOVA_BROWSER_CDP_URL':'', 'NOVA_BROWSER_MODE':'attach', 'NOVA_BROWSER':'auto'})
    def test_running_brave_without_cdp_never_launches_a_new_profile(self):
        with patch.object(agent,'discover_browser_sessions',return_value={'running_browsers':[{'browser':'brave'}],'debug_sessions':[]}):
            with self.assertRaisesRegex(agent.BrowserSessionRequired,'No new browser'):
                agent.ensure_browser()
        agent._playwright.chromium.launch_persistent_context.assert_not_called()

    @patch.dict(os.environ, {'NOVA_BROWSER_CDP_URL':'', 'NOVA_BROWSER_MODE':'attach', 'NOVA_BROWSER':'auto'})
    def test_discovered_brave_attaches_without_opening_an_empty_tab(self):
        context=Mock();context.pages=[]
        agent._playwright.chromium.connect_over_cdp.return_value=SimpleNamespace(contexts=[context])
        with patch.object(agent,'discover_browser_sessions',return_value={'running_browsers':[{'browser':'brave'}],'debug_sessions':[{'browser':'brave','endpoint':'http://127.0.0.1:9222'}]}):
            agent.ensure_browser()
        self.assertEqual(agent._session_mode,'user_attached_cdp')
        self.assertEqual(agent._channel,'brave')
        self.assertIsNone(agent._page)
        context.new_page.assert_not_called()
        agent._playwright.chromium.launch_persistent_context.assert_not_called()

    @patch.dict(os.environ, {'NOVA_BROWSER_CDP_URL':'http://127.0.0.1:9222', 'NOVA_BROWSER_MODE':'managed'})
    def test_failed_explicit_attachment_never_silently_falls_back(self):
        agent._playwright.chromium.connect_over_cdp.side_effect=RuntimeError('not running')
        with self.assertRaises(agent.BrowserSessionRequired): agent.ensure_browser()
        agent._playwright.chromium.launch_persistent_context.assert_not_called()


if __name__=='__main__': unittest.main()
