import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from harness.agent_orchestrator import AgentOrchestrator
from voice.interaction import Dialogue
from voice.reasoner import GroqReasoner


class TestDialogueContinuity(unittest.TestCase):
    def test_dialogue_snapshot_and_restore(self):
        d = Dialogue()
        d.topic = 'deployment'
        d.target = 'prod'
        d.language = 'en'
        d._listening = True
        snap = d.snapshot()

        d.reset()
        self.assertEqual(d.topic, '')
        self.assertFalse(d._listening)

        d.restore(snap)
        self.assertEqual(d.topic, 'deployment')
        self.assertEqual(d.target, 'prod')
        self.assertEqual(d.language, 'en')
        self.assertTrue(d._listening)


class TestGroqReasonerContinuity(unittest.IsolatedAsyncioTestCase):
    async def test_reasoner_injects_memory_context(self):
        captured = {}

        async def fake_post(url, headers=None, json=None):
            captured['json'] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            resp.json.return_value = {'choices': [{'message': {'content': 'Use cached token.'}}]}
            return resp

        client = MagicMock()
        client.post = AsyncMock(side_effect=fake_post)
        reasoner = GroqReasoner(['gsk_test_key_123456'], client=client, context_provider=lambda: 'User prefers concise answers.')
        with patch('control.budget.reserve'):
            res = await reasoner('How should I auth?')
        self.assertEqual(res, {'output': 'Use cached token.'})
        sys_msg = captured['json']['messages'][0]['content']
        self.assertIn('User prefers concise answers.', sys_msg)


class TestOrchestratorContinuity(unittest.TestCase):
    def test_team_assignment_carries_memory_context(self):
        orch = AgentOrchestrator(executables={'gemini': '/bin/echo'}, memory_context_provider=lambda: 'Repo uses pytest.')
        orch.teams['t1'] = {'id': 't1', 'memory_context': 'Repo uses pytest.'}
        orch.delegate = MagicMock(return_value={'id': 'job1'})

        orch._delegate_team_assignment({'agent': 'gemini'}, 'Run tests', '/tmp', 60, team_id='t1')
        orch.delegate.assert_called_once()
        prompt_arg = orch.delegate.call_args[0][1]
        self.assertIn('[Memory Context]', prompt_arg)
        self.assertIn('Repo uses pytest.', prompt_arg)
        self.assertIn('Run tests', prompt_arg)
