"""Native history exports work independently of tmux scrollback and active screen."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest


WRAPPER = Path(__file__).resolve().parents[1] / 'wrapper'
SESSION = '11111111-1111-4111-8111-111111111111'
OTHER_SESSION = '22222222-2222-4222-8222-222222222222'


def message(role, text):
    return {'type': 'response_item', 'timestamp': '2026-11-11T00:00:00Z', 'payload': {
        'type': 'message', 'role': role, 'content': [{'type': 'input_text', 'text': text}]}}


@unittest.skipUnless(Path('/proc/self/fd').is_dir() and shutil.which('tmux'), 'Linux tmux integration')
class HistoryExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tma-history-test-', dir='/tmp')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.socket = str(self.root / 'socket')
        self.env = dict(os.environ, TMUX=self.socket + ',0,0')
        self.config = self.root / 'config with spaces'
        self.script = self.root / 'fake-agent.py'
        self.script.write_text('''
import ctypes, json, os, pathlib, signal, sys
backend, transcript, ready, config, session = sys.argv[1:]
ctypes.CDLL(None).prctl(15, backend.encode(), 0, 0, 0)
stream = open(transcript)
if backend == 'claude':
    sessions = pathlib.Path(config) / 'sessions'
    sessions.mkdir(parents=True)
    (sessions / (str(os.getpid()) + '.json')).write_text(json.dumps({
        'sessionId': session, 'tmux': 'test:@0.' + os.environ['TMUX_PANE'],
        'procStart': pathlib.Path('/proc/self/stat').read_text().split()[21]
    }))
if backend == 'agy':
    lock_path = pathlib.Path(config) / 'presence' / (session + '.lock')
    lock_path.parent.mkdir(parents=True)
    lock = lock_path.open('w')
pathlib.Path(ready).write_text(str(os.getpid()))
while True:
    signal.pause()
''')

    def tmux(self, *args):
        return subprocess.check_output(['tmux', '-S', self.socket] + list(args),
                                       universal_newlines=True).strip()

    def start(self, backend='codex', rows=None, codex_log_name=None):
        if rows is None:
            rows = [message('user', 'question before compaction'),
                    {'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'question before compaction'}},
                    message('assistant', '早期回答'),
                    {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'test_tool', 'arguments': '{}'}},
                    {'type': 'compacted', 'payload': {'message': 'compaction summary'}},
                    message('user', 'question after compaction'),
                    message('assistant', 'latest answer')]
        if backend == 'agy':
            directory = self.config / 'brain' / SESSION / '.system_generated' / 'logs'
        elif backend == 'claude':
            directory = self.config / 'projects' / 'project'
        else:
            directory = self.root / 'logs with spaces $(literal)'
        directory.mkdir(parents=True)
        if backend == 'codex':
            name = 'rollout-2026-11-11T00-00-00-' + SESSION + '.jsonl'
        elif backend == 'agy':
            name = 'transcript_full.jsonl'
        else:
            name = SESSION + '.jsonl'
        self.log = directory / (codex_log_name or name)
        if backend == 'gemini':
            rows = [dict(sessionId=SESSION, projectHash='test-project', kind='main')] + rows
        self.log.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows))
        ready = self.root / 'ready'
        argv = ['env', 'CLAUDE_CONFIG_DIR=' + str(self.config), 'CODEX_HOME=' + str(self.config),
                'python3', str(self.script),
                backend, str(self.log), str(ready), str(self.config), SESSION]
        self.pane = self.tmux('-f', '/dev/null', 'new-session', '-d', '-s', 'test', '-P', '-F', '#{pane_id}',
                              ' '.join(shlex.quote(arg) for arg in argv))
        self.addCleanup(lambda: subprocess.run(['tmux', '-S', self.socket, 'kill-server'], stderr=subprocess.DEVNULL))
        deadline = time.monotonic() + 5
        while not ready.exists():
            self.assertLess(time.monotonic(), deadline, 'fake process did not start')
            time.sleep(0.05)
        self.pid = ready.read_text()
        self.env.update(TMUX_PANE=self.pane,
                        AI_AGENT_STATE_LOG=str(self.root / 'state.log'),
                        AI_AGENT_PROMPT_LOG=str(self.root / 'prompts.jsonl'))
        self.tmux('set-option', '-p', '-t', self.pane, '@ai_agent_attribute', 'test')
        if backend == 'gemini':
            self.gemini_hook('SessionStart')
        # There is deliberately no conversation text on the screen or in history.
        self.assertEqual(self.tmux('capture-pane', '-p', '-S', '-', '-t', self.pane), '')

    def export(self, format='markdown'):
        return subprocess.run(['bash', str(WRAPPER / 'history.sh'), self.pane, format], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def gemini_hook(self, event, **fields):
        payload = dict(hook_event_name=event, session_id=SESSION,
                       transcript_path=str(self.log), cwd=str(self.root))
        payload.update(fields)
        result = subprocess.run(['bash', str(WRAPPER / 'gemini/hook.sh')], input=json.dumps(payload),
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_agy_ignores_stale_hook_metadata_when_a_conversation_is_resumed(self):
        timestamp = '2026-11-26T00:00:00Z'
        self.start('agy', rows=[
            dict(type='USER_INPUT', created_at=timestamp,
                 content='<USER_REQUEST>\n当前会话\n</USER_REQUEST>\n<ADDITIONAL_METADATA>internal'),
            dict(type='PLANNER_RESPONSE', status='DONE', created_at=timestamp, content='current answer'),
            dict(type='RUN_COMMAND', created_at=timestamp, content='tool result'),
        ])
        stale = self.root / 'old.jsonl'
        stale.write_text('older conversation\n')
        self.tmux('set-option', '-p', '-t', self.pane, '@tma_agy_transcript',
                  json.dumps(dict(session_id=OTHER_SESSION, path=str(stale))))
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('当前会话', result.stdout)
        self.assertIn('current answer', result.stdout)
        for hidden in ('ADDITIONAL_METADATA', 'older conversation', 'tool result'):
            self.assertNotIn(hidden, result.stdout)
        self.assertEqual(self.export('jsonl').stdout, self.log.read_text())

    def test_gemini_updates_messages_and_keeps_original_tool_records(self):
        self.start('gemini', rows=[
            {'id': 'u1', 'type': 'user', 'content': [{'text': 'Gemini 问题'}, {'inlineData': {'data': 'image data'}}]},
            {'id': 'a1', 'type': 'gemini', 'content': 'partial answer'},
            {'id': 'a1', 'type': 'gemini', 'content': 'completed answer',
             'thoughts': [{'description': 'internal thought'}],
             'toolCalls': [{'id': 'tool1', 'result': 'original result'}]},
            {'$patch': {'id': 'a1', 'content': 'patched answer',
                        'toolCalls': [{'id': 'tool1', 'result': 'updated result'}]}},
            {'$set': {'lastUpdated': '2026-11-12T00:00:00Z'}}
        ])
        self.gemini_hook('BeforeAgent', prompt='Gemini 问题')
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Gemini 问题', result.stdout)
        self.assertEqual(result.stdout.count('patched answer'), 1)
        self.assertNotIn('partial answer', result.stdout)
        self.assertNotIn('completed answer', result.stdout)
        self.assertNotIn('internal thought', result.stdout)
        self.assertIn('[attachment;', result.stdout)
        self.assertEqual(self.export('jsonl').stdout, self.log.read_text())
        self.assertEqual(self.tmux('show-option', '-pqv', '-t', self.pane, '@ai_agent_running'), '1')
        session = subprocess.check_output(['bash', str(WRAPPER / 'dispatch.sh'), 'gemini',
                                           'session_id', self.pid, self.pane], env=self.env, universal_newlines=True)
        self.assertEqual(session.strip(), SESSION)

    def test_gemini_rewind_batch_updates_and_replacement_follow_native_order(self):
        self.start('gemini', rows=[
            {'id': 'old', 'type': 'user', 'content': 'before replacement'},
            {'$set': {'messages': [
                {'id': 'u1', 'type': 'user', 'content': 'kept question'},
                {'id': 'a1', 'type': 'gemini', 'content': 'rewound answer'}]}},
            {'$rewindTo': 'a1'},
            {'id': 'a2', 'type': 'gemini', 'content': 'new answer'},
            {'id': 'u2', 'type': 'user', 'content': 'removed question'},
            {'$patch': {'updates': [{'id': 'a2', 'content': 'final answer'}],
                        'removeIds': ['u2'], 'orderIds': ['a2', 'u1']}}
        ])
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index('final answer'), result.stdout.index('kept question'))
        for text in ('before replacement', 'rewound answer', 'removed question', 'new answer'):
            self.assertNotIn(text, result.stdout)
        self.assertEqual(self.export('jsonl').stdout, self.log.read_text())

    def test_gemini_session_switch_follows_hook_instead_of_old_open_log(self):
        self.start('gemini', rows=[{'id': 'old', 'type': 'user', 'content': 'old session'}])
        new_log = self.log.parent / "new 'session'.jsonl"
        new_log.write_text(json.dumps({'sessionId': OTHER_SESSION, 'kind': 'main'}) + '\n' +
                           json.dumps({'id': 'new', 'type': 'user', 'content': 'resumed session'}) + '\n')
        self.gemini_hook('SessionStart', session_id=OTHER_SESSION, transcript_path=str(new_log))
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('resumed session', result.stdout)
        self.assertNotIn('old session', result.stdout)
        self.assertEqual(self.export('jsonl').stdout, new_log.read_text())

    def test_gemini_empty_new_session_and_session_end_do_not_reuse_old_log(self):
        self.start('gemini', rows=[])
        self.gemini_hook('SessionStart', session_id=OTHER_SESSION, transcript_path='')
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('has not created a transcript', result.stderr)
        self.assertEqual(result.stdout, '')
        self.gemini_hook('SessionEnd')
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('next native hook', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_gemini_rejects_stale_process_and_wrong_session_metadata(self):
        self.start('gemini', rows=[])
        raw = self.tmux('show-option', '-pqv', '-t', self.pane, '@tma_gemini_session')
        binding = json.loads(raw)
        for key in ('pid', 'process_start'):
            altered = dict(binding)
            altered[key] = '0'
            self.tmux('set-option', '-p', '-t', self.pane, '@tma_gemini_session', json.dumps(altered))
            result = self.export()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Stale Gemini session metadata', result.stderr)
        self.gemini_hook('SessionStart', session_id=OTHER_SESSION)
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('does not match', result.stderr)

    def test_codex_keeps_pre_compaction_history_without_event_duplicates(self):
        self.start()
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count('question before compaction'), 1)
        self.assertIn('早期回答', result.stdout)
        self.assertIn('compaction summary', result.stdout)
        self.assertIn('latest answer', result.stdout)
        self.assertNotIn('test_tool', result.stdout)
        self.assertIn(str(self.log.resolve()), result.stdout)

    def test_codex_prefers_the_open_segment_over_the_older_rollout(self):
        self.start(codex_log_name=f'rollout-2026-11-12T00-00-00-{SESSION}_{OTHER_SESSION}.jsonl',
                   rows=[message('user', 'current question'), message('assistant', 'current answer')])
        logs = self.config / 'sessions'
        logs.mkdir(parents=True)
        (logs / f'rollout-2026-11-11T00-00-00-{SESSION}.jsonl').write_text(
            json.dumps(message('user', 'stale question')) + '\n')

        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('current answer', result.stdout)
        self.assertNotIn('stale question', result.stdout)
        self.assertEqual(self.export('jsonl').stdout, self.log.read_text())

    def test_codex_without_an_open_rollout_finds_the_latest_segment_for_the_session(self):
        self.start(codex_log_name='idle', rows=[])
        logs = self.config / 'sessions'
        logs.mkdir(parents=True)
        for name, content in (
            (f'rollout-2026-11-11T00-00-00-{SESSION}.jsonl', 'old rollout'),
            (f'rollout-2026-11-12T00-00-00-{SESSION}_{OTHER_SESSION}.jsonl', 'latest segment'),
            (f'rollout-2026-11-13T00-00-00-{OTHER_SESSION}_{SESSION}.jsonl', 'other session'),
        ):
            (logs / name).write_text(json.dumps(message('assistant', content)) + '\n')

        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('latest segment', result.stdout)
        self.assertNotIn('old rollout', result.stdout)
        self.assertNotIn('other session', result.stdout)

    def last_message(self):
        return subprocess.run(['bash', str(WRAPPER / 'dispatch.sh'), 'codex', 'last_message',
                               self.pane, self.pid], env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_codex_copy_uses_completed_answer_during_a_later_unfinished_turn(self):
        self.start(rows=[
            message('assistant', 'earlier answer'),
            {'type':'event_msg', 'payload':{'type':'task_complete', 'last_agent_message':'earlier answer'}},
            message('assistant', 'latest **complete** answer\n\n第二段'),
            {'type':'event_msg', 'payload':{'type':'task_complete', 'last_agent_message':'latest **complete** answer\n\n第二段'}},
            message('user', 'another request'),
            message('assistant', 'in-progress commentary'),
            {'type':'event_msg', 'payload':{'type':'turn_aborted'}},
        ])
        # No clipboard buffers or TUI key handler are available in this pane.
        self.assertEqual(self.tmux('list-buffers'), '')
        result = self.last_message()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'latest **complete** answer\n\n第二段\n')
        self.assertEqual(self.tmux('list-buffers'), '')
        self.assertEqual(self.tmux('capture-pane', '-p', '-t', self.pane), '')

    def test_codex_copy_without_a_completed_answer_is_an_explicit_error(self):
        self.start(rows=[message('user', 'question'), message('assistant', 'still working')])
        result = self.last_message()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertIn('No completed Codex response', result.stderr)

    def test_copy_menu_writes_exact_answer_without_terminal_clipboard_support(self):
        answer = 'A complete answer\n\nwith **formatting**.'
        self.start(rows=[{'type':'event_msg', 'payload':{
            'type':'task_complete', 'last_agent_message':answer}}])
        target = self.root / 'destination'
        target.mkdir()
        result = subprocess.run(['bash', str(WRAPPER.parent / 'ai/copy_last_message_to_learn.sh'),
            self.pane, 'replace'], env=dict(self.env, LEARN_MSG_DIR=str(target)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((target / 'msg.md').read_text(), answer + '\n')
        self.assertEqual(self.tmux('save-buffer', '-b', 'tma-last-message-' + self.pane[1:], '-'), answer)

    def test_jsonl_is_the_exact_source_including_tools_and_unknown_records(self):
        self.start(rows=[message('user', '请检查'),
                         {'type': 'unknown_future_record', 'payload': {'nested': [1, 2]}},
                         {'type': 'response_item', 'payload': {'type': 'function_call_output', 'output': 'original tool result'}}])
        result = self.export('jsonl')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.log.read_text())

    def test_legacy_event_only_logs_are_readable(self):
        self.start(rows=[{'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'legacy question'}},
                         {'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': 'legacy answer'}}])
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('legacy question', result.stdout)
        self.assertIn('legacy answer', result.stdout)

    def test_incomplete_record_is_an_error_not_a_partial_success(self):
        self.start()
        with self.log.open('a') as stream:
            stream.write('{"type":')
        result = self.export('jsonl')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertIn('invalid JSON', result.stderr)

    def test_claude_uses_target_config_and_retains_streamed_text_blocks(self):
        self.start('claude', rows=[
            {'type': 'user', 'message': {'content': 'Claude question'}},
            {'type': 'assistant', 'message': {'id': 'answer', 'content': [{'type': 'text', 'text': 'first block'}]}},
            {'type': 'assistant', 'message': {'id': 'answer', 'content': [{'type': 'text', 'text': 'second block'}]}},
            {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'tool payload'}]}}
        ])
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ('Claude question', 'first block', 'second block'):
            self.assertIn(text, result.stdout)
        self.assertNotIn('tool payload', result.stdout)
        self.assertEqual(self.export('jsonl').stdout, self.log.read_text())

    def test_claude_parked_pane_exports_the_job_on_screen(self):
        self.start('claude', rows=[{'type': 'user', 'message': {'content': 'parked parent'}}])
        state_path = self.config / 'sessions' / (self.pid + '.json')
        state = json.loads(state_path.read_text())
        state['parkedJobId'] = 'job123'
        state_path.write_text(json.dumps(state))
        job = self.config / 'jobs' / 'job123'
        job.mkdir(parents=True)
        (job / 'state.json').write_text(json.dumps({'resumeSessionId': OTHER_SESSION}))
        (self.log.parent / (OTHER_SESSION + '.jsonl')).write_text(json.dumps({
            'type': 'user', 'message': {'content': 'visible background job'}}) + '\n')
        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('visible background job', result.stdout)
        self.assertNotIn('parked parent', result.stdout)

    def test_missing_or_ambiguous_transcript_is_explicit(self):
        self.start('claude', rows=[])
        alternate = self.config / 'projects' / 'other-project'
        alternate.mkdir()
        duplicate = alternate / self.log.name
        duplicate.write_text('')
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('found 2', result.stderr)
        duplicate.unlink()
        self.log.unlink()
        result = self.export()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('found 0', result.stderr)

    def test_unimplemented_backend_does_not_export_the_screen(self):
        self.start()
        result = subprocess.run(['bash', str(WRAPPER / 'dispatch.sh'), 'default', 'history', self.pane, self.pid],
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 69, result.stderr)
        self.assertIn('does not support history', result.stderr)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
