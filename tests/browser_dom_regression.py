"""Headless local browser checks; no accounts, provider calls or user tabs."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
import browser_agent as agent
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright=None


@unittest.skipUnless(sync_playwright, 'Install Playwright to run DOM regressions')
class BrowserDomRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright=sync_playwright().start()
        cls.browser=cls.playwright.chromium.launch(channel='msedge',headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close();cls.playwright.stop()

    def setUp(self):
        agent._context=self.browser.new_context()
        agent._page=agent._context.new_page();agent._channel='msedge'
        agent._session_mode='user_attached_cdp'
        agent._page.route('https://fixture.test/**',lambda route:route.fulfill(body='<h1>Task content</h1><input aria-label="Draft">'))
        agent._page.goto('https://fixture.test/app')

    def tearDown(self):
        agent._context.close();agent._context=agent._page=None

    def test_full_dom_text_shadow_roots_and_credentials(self):
        page=agent._page
        page.set_content('<p>'+'earlier '*2000+'</p><div hidden>Hidden DOM context</div><button>Last control</button><input type="password" value="never-expose-this"><script>window.secret="script-secret"</script><div id="shadow"></div><iframe srcdoc="<p>Frame context</p>"></iframe>')
        page.locator('iframe').wait_for()
        page.evaluate('document.querySelector("#shadow").attachShadow({mode:"open"}).innerHTML="<p>Shadow context</p>"')
        result=agent.observe_page(page)
        self.assertIn('Last control',result['visible_text'])
        dom=result['dom_snapshot']
        self.assertFalse(dom['truncated']);self.assertTrue(dom['complete'])
        self.assertIn('Hidden DOM context',dom['frames'][0]['html'])
        self.assertIn('Shadow context',dom['frames'][0]['shadow_roots'][0]['html'])
        self.assertIn('Frame context',str(dom['frames'][1]))
        self.assertNotIn('never-expose-this',str(result));self.assertNotIn('script-secret',str(result))

    def test_existing_tab_cookie_and_draft_survive_same_url_navigation(self):
        page=agent._page
        agent._context.add_cookies([{'name':'fixture_session','value':'signed-in','url':'https://fixture.test'}])
        page.locator('input').fill('Retain this draft')
        count=len(agent._context.pages)
        result=agent.execute({'command':'navigate','url':'https://fixture.test/app/'})
        self.assertIs(agent._page,page)
        self.assertEqual(len(agent._context.pages),count)
        self.assertEqual(page.locator('input').input_value(),'Retain this draft')
        self.assertIn('Retain this draft',result['post_action_observation']['dom_snapshot']['frames'][0]['html'])
        self.assertEqual(agent._context.cookies()[0]['value'],'signed-in')
        self.assertIn('dom_snapshot',result['post_action_observation'])

    def test_same_origin_navigation_reuses_existing_tab(self):
        page=agent._page;count=len(agent._context.pages)
        agent.execute({'command':'navigate','url':'https://fixture.test/other'})
        self.assertIs(agent._page,page);self.assertEqual(len(agent._context.pages),count)

    def test_edit_login_prompt_after_old_text_limit_is_detected(self):
        agent._page.set_content('<p>'+'earlier '*2000+'</p><p>Sign in to edit this page.</p>')
        self.assertTrue(agent.observe_page(agent._page)['auth_required'])


if __name__=='__main__': unittest.main()
