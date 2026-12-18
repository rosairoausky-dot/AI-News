import unittest
from datetime import datetime
from refresh_social import parse,host_matches,relevant,projects,deduplicate
from agent import CST

class SocialTests(unittest.TestCase):
    def test_index_duplicates_keep_project_associations(self):
        a={'channel':'X/Twitter','title':'Sora video','publishedAt':'2026-12-18','id':'a','projectIds':['one'],'domains':['video']}
        b={**a,'id':'b','projectIds':['two'],'domains':['world']}
        rows=deduplicate([a,b])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['projectIds'],['one','two'])
        self.assertEqual(rows[0]['domains'],['video','world'])
    def test_domain_restriction(self):
        self.assertFalse(host_matches('https://x.com.bad.example',('x.com',)))
        self.assertFalse(host_matches('https://openai.com/',('x.com',)))
        self.assertTrue(host_matches('https://x.com/',('x.com',)))

    def test_unrelated_index_result_rejected(self):
        p={'project':'Sora / Sora 2'}
        self.assertFalse(relevant({'title':'Unrelated politics','summary':''},p))
        self.assertTrue(relevant({'title':'Sora video generation','summary':''},p))

    def test_publisher_and_missing_date(self):
        p={'id':'sora','domain':'video'}
        raw=b'<rss><channel><item><title>Sora video release</title><link>https://news.google.com/a</link><source url="https://openai.com">OpenAI</source><pubDate>Fri, 18 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>'
        self.assertEqual(parse(raw,p,'X/Twitter','q',datetime(2026,12,18,10,tzinfo=CST))[0],[])
        raw=raw.replace(b'https://openai.com',b'https://x.com')
        self.assertEqual(len(parse(raw,p,'X/Twitter','q',datetime(2026,12,18,10,tzinfo=CST))[0]),1)

    def test_complete_project_inventory(self):
        rows=projects()
        self.assertEqual(len(rows),113)
        self.assertEqual(len({p['id'] for p in rows}),113)
        self.assertTrue(all(p['id'] and p['domain'] and p['project'] for p in rows))

if __name__=='__main__':unittest.main()
