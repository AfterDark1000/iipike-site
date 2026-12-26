import unittest
from unittest.mock import Mock
import json
from scripts.livejournal_tags import article_tags, load_registry, tag_set
from scripts.livejournal_retag import plan

REG = {'schema_version': 1, 'companies': [{'key':'xai','name':'xAI'}, {'key':'openai','name':'OpenAI'}, {'key':'anthropic','name':'Anthropic'}], 'products':[{'key':'grok','name':'Grok'}, {'key':'chatgpt','name':'ChatGPT'}, {'key':'claude','name':'Claude'}]}

class TagTests(unittest.TestCase):
    def test_grok(self):
        d = dict(title='Маск дарит Grok Bot', companies=['xai','openai'], products=['grok','chatgpt'], topics=['business','agents','apps'])
        self.assertEqual(article_tags(d, REG), 'xAI, Grok, ИИ в бизнесе, ИИ-агенты, Приложения и сервисы')
    def test_headline_preference(self):
        d = dict(title='Claude и Anthropic', companies=['openai','anthropic'], products=['chatgpt','claude'], rubric='skynet', topics=['agents','safety','cybersecurity'])
        self.assertEqual(article_tags(d, REG), 'Скайнет, Anthropic, Claude, ИИ-агенты, Безопасность ИИ, Кибербезопасность')
    def test_roundup(self):
        d = dict(title='Нейросети недели: Grok и Claude', companies=['xai'], products=['grok'], topics=['models','audio'])
        self.assertEqual(article_tags(d, REG), 'Нейросети недели, Модели ИИ, Голос и звук')
    def test_missing_registry_or_metadata(self):
        self.assertEqual(article_tags({'topics':['safety'],'companies':['xai']}, {}), 'Безопасность ИИ')
        self.assertEqual(article_tags({}), '')
    def test_dedup_and_commas(self):
        d = dict(topics=['entertainment','entertainment','safety','science','agents','models','audio','search'])
        self.assertEqual(len(tag_set(article_tags(d, REG))), 6)
    def test_bad_registry(self):
        s = Mock(); s.read.side_effect = ValueError('offline')
        self.assertEqual(load_registry(s), {})
    def test_plan_never_edits(self):
        c = Mock(); c.read.return_value = [dict(itemid=2, subject='Test', security='public', props={'taglist':'ХПИИ, нейросети, искусственный интеллект'})]
        posts = [dict(status='PUBLISHED', slug='test', ack=json.dumps(dict(itemid=2,ditemid=747,url='https://iipike.livejournal.com/747.html')))]
        rows = [dict(id='test', title='Test', topics=['safety'])]
        plan(c, posts, rows, REG)
        c.call.assert_not_called()
        c.read.assert_called_once_with(2)
    def test_manual_tags_preserved(self):
        c = Mock(); c.read.return_value = [dict(itemid=2, subject='Test', props={'taglist':'ручная метка'})]
        posts = [dict(status='PUBLISHED', slug='test', ack=json.dumps(dict(itemid=2,ditemid=747)))]
        from unittest.mock import patch
        with patch('builtins.print') as out:
            plan(c, posts, [dict(id='test',title='Test',topics=['safety'])], REG)
            out.assert_called_once_with('SKIP_CUSTOM_OR_UNKNOWN_TAGS', 'test')
        c.call.assert_not_called()
