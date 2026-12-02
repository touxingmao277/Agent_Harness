"""Opt-in Docker and MongoDB audit acceptance with exclusively owned resources."""

import asyncio
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient
import httpx

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.docker_runtime import DockerIsolatedSkillRuntime
from src.agent.skills.execution_contracts import LocalWebSearchRequest, parse_execution_manifest
from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings, _hash_directory
from src.agent.tools.local_skill import _audit_run, _run
from src.api_view.services.audit_service import AuditRepository, AuditWriter, set_active_writer
from src.test.test_local_skill_execution_e2e import TestLocalSkillDockerE2E, _FIXTURE_ROOT


def _terminate_process_tree(process):
    if os.name == 'nt':
        subprocess.run(
            ['taskkill', '/PID', str(process.pid), '/T', '/F'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


class TestProcessTreeCleanup(unittest.TestCase):
    def test_windows_cleanup_terminates_launcher_process_tree(self):
        from unittest.mock import Mock, patch

        process = Mock(pid=4321)
        with patch('src.test.test_audit_real_runtime_e2e.os.name', 'nt'), \
                patch('src.test.test_audit_real_runtime_e2e.subprocess.run') as run:
            _terminate_process_tree(process)

        run.assert_called_once_with(
            ['taskkill', '/PID', '4321', '/T', '/F'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        process.wait.assert_called_once_with(timeout=10)


class TestRealAuditRuntime(TestLocalSkillDockerE2E):
    async def test_real_chat_failure_audit_and_history(self):
        mongo_name = 'erp-audit-chat-' + self._suffix
        mongo = await asyncio.to_thread(self._client.containers.run, 'mongo:6.0', name=mongo_name,
            detach=True, ports={'27017/tcp': ('127.0.0.1', None)}, labels={'erp.local-skill-e2e': self._suffix})
        self._owned_containers.add(mongo_name)
        await asyncio.to_thread(mongo.reload)
        mongo_port = int(mongo.attrs['NetworkSettings']['Ports']['27017/tcp'][0]['HostPort'])
        mongo_client = AsyncIOMotorClient('127.0.0.1', mongo_port, serverSelectionTimeoutMS=500)
        process = None
        try:
            for attempt in range(40):
                try:
                    await mongo_client.admin.command('ping')
                    break
                except Exception:
                    if attempt == 39: raise
                    await asyncio.sleep(.25)
            staged = SkillRecord(skill_id='audit-never-enabled', version='1.0.0',
                source_url='https://example.com/audit-never-enabled.zip', content_hash='a' * 64,
                status=SkillStatus.INSTALLED_DISABLED, storage_path='not-loaded/SKILL.md')
            await mongo_client['audit_chat_acceptance'].skill_registry.insert_one(staged.model_dump(mode='json'))
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, MONGODB_URI=f'mongodb://127.0.0.1:{mongo_port}',
                MONGODB_DB_NAME='audit_chat_acceptance', SKILL_REGISTRY_ENABLED='true',
                LOCAL_SKILL_EXECUTION_ENABLED='false', PYTHONIOENCODING='utf-8')
            process = subprocess.Popen([os.sys.executable, '-m', 'uvicorn', 'src.api_view.web_main:app',
                '--host', '127.0.0.1', '--port', str(port)], env=env, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}', timeout=180) as http:
                for attempt in range(100):
                    if process.poll() is not None: self.fail('temporary API exited before readiness')
                    try:
                        if (await http.get('/health', timeout=1)).status_code == 200: break
                    except httpx.HTTPError:
                        pass
                    if attempt == 99: self.fail('temporary API not ready')
                    await asyncio.sleep(.2)
                thread_id = str(uuid.uuid4())
                response = await http.post('/api/chat/stream', json={'thread_id': thread_id, 'user_id': 'user-001',
                    'message': '请调用 load_local_skill 加载本地 Skill audit-never-enabled，并报告结果。'})
                self.assertEqual(response.status_code, 200)
                import json
                blocks = []
                for chunk in response.text.split('\n\n'):
                    lines = chunk.splitlines()
                    event = next((line[7:] for line in lines if line.startswith('event: ')), None)
                    data = next((line[6:] for line in lines if line.startswith('data: ')), None)
                    if event and data:
                        blocks.append((event, json.loads(data)))
                self.assertTrue(any(event == 'done' for event, _ in blocks))
                operations = [data['operation'] for event, data in blocks if event == 'skill_operation' and isinstance(data.get('operation'), dict)]
                self.assertTrue(operations, 'model did not call load_local_skill')
                operation = operations[-1]
                self.assertEqual(operation['error_code'], 'skill_not_loadable')
                operation_id, error_id = operation['operation_id'], operation['error_id']
                for _ in range(50):
                    audit = await http.get(f'/api/audit/{operation_id}')
                    if audit.status_code == 200 and len(audit.json()['events']) >= 2: break
                    await asyncio.sleep(.1)
                self.assertEqual(audit.status_code, 200)
                self.assertEqual({event['thread_id'] for event in audit.json()['events']}, {thread_id})
                error = await http.get(f'/api/audit/errors/{error_id}')
                self.assertEqual(error.status_code, 200)
                self.assertEqual(error.json()['error_code'], operation['error_code'])
                self.assertEqual(error.json()['next_action'], operation['next_action'])
                history = await http.get(f'/api/chat/{thread_id}/history')
                self.assertEqual(history.status_code, 200)
                self.assertIn(operation_id, history.text)
                self.assertIn(error_id, history.text)
                conversations = await http.get('/api/history', params={'user_id': 'user-001'})
                self.assertEqual(conversations.status_code, 200)
                saved_conversation = next(item for item in conversations.json()['conversations'] if item['thread_id'] == thread_id)
                browser_env = dict(os.environ, AUDIT_E2E_API=f'http://127.0.0.1:{port}',
                    AUDIT_E2E_OPERATION=operation_id, AUDIT_E2E_ERROR=error_id,
                    AUDIT_E2E_TITLE=saved_conversation['title'])
                browser = await asyncio.create_subprocess_exec('node', 'e2e/audit-history-real.cjs',
                    cwd=str(Path(__file__).resolve().parents[2] / 'frontend'), env=browser_env,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                stdout, stderr = await asyncio.wait_for(browser.communicate(), timeout=100)
                self.assertEqual(browser.returncode, 0, stderr.decode('utf-8', errors='replace'))
                self.assertIn(b'real history reload verified', stdout)
                await asyncio.to_thread(mongo.stop)
                audit_unavailable = await http.get(f'/api/audit/{operation_id}')
                self.assertEqual(audit_unavailable.status_code, 503)
                unavailable_diagnostics = await http.get('/api/diagnostics')
                self.assertEqual(unavailable_diagnostics.status_code, 200)
                mongodb = next(item for item in unavailable_diagnostics.json()['items'] if item['component'] == 'mongodb')
                self.assertEqual(mongodb['status'], 'unknown')
                await asyncio.to_thread(mongo.start)
        finally:
            if process is not None:
                await asyncio.to_thread(_terminate_process_tree, process)
            mongo_client.close()

    async def test_real_mongo_and_docker_failure_audit(self):
        await asyncio.to_thread(self._create_topology)
        health = await asyncio.to_thread(self._wait_for_runtime_health)
        self.assertTrue(health.available, health.diagnostic_code)
        mongo_name = 'erp-audit-runtime-' + self._suffix
        mongo = await asyncio.to_thread(self._client.containers.run, 'mongo:6.0', name=mongo_name,
            detach=True, ports={'27017/tcp': ('127.0.0.1', None)}, labels={'erp.local-skill-e2e': self._suffix})
        self._owned_containers.add(mongo_name)
        await asyncio.to_thread(mongo.reload)
        port = int(mongo.attrs['NetworkSettings']['Ports']['27017/tcp'][0]['HostPort'])
        client = AsyncIOMotorClient('127.0.0.1', port, serverSelectionTimeoutMS=500, tz_aware=True)
        writer = None
        try:
            for attempt in range(40):
                try:
                    await client.admin.command('ping')
                    break
                except Exception:
                    if attempt == 39: raise
                    await asyncio.sleep(.25)
            repository = AuditRepository(client['audit_acceptance'].events)
            await repository.ensure_indexes()
            writer = AuditWriter(repository)
            writer.start()
            set_active_writer(writer)
            with tempfile.TemporaryDirectory(prefix='erp-audit-fixture-') as root:
                skill = Path(root) / 'fixture'
                shutil.copytree(_FIXTURE_ROOT / 'search_skill', skill)
                manifest = parse_execution_manifest((skill / 'SKILL.md').read_text(encoding='utf-8'))
                for scenario, script, expected in [
                    ('success', None, None),
                    ('invalid', 'print("not-json")\n', 'invalid_skill_output'),
                    ('timeout', 'import time\ntime.sleep(10)\n', 'skill_timeout'),
                    ('docker_unavailable', None, 'sandbox_unavailable'),
                    ('proxy_unavailable', None, 'network_policy_unavailable'),
                ]:
                    if script is not None:
                        (skill / 'scripts' / 'search.py').write_text(script, encoding='utf-8')
                    record = SkillRecord(skill_id='fixture', version='1', source_url='https://example.com/fixture',
                        content_hash=_hash_directory(skill), status=SkillStatus.ACTIVE,
                        storage_path=str(skill / 'SKILL.md'), execution_ready=True,
                        execution_manifest=manifest.model_dump(mode='json'))
                    if scenario == 'proxy_unavailable':
                        await asyncio.to_thread(self._proxy.stop)
                        health = await asyncio.to_thread(self._wait_for_runtime_health)
                        self.assertFalse(health.available)
                    if scenario == 'docker_unavailable':
                        import docker
                        runtime = DockerIsolatedSkillRuntime(config=self._runtime_config(),
                            client_factory=lambda: docker.DockerClient(base_url='tcp://127.0.0.1:1', timeout=1))
                    else:
                        runtime = DockerIsolatedSkillRuntime(config=self._runtime_config(), health_checker=lambda _: health)
                    executor = LocalSkillExecutor(settings=LocalSkillRuntimeSettings(enabled=True, image=self._runtime_image,
                        timeout_seconds=1 if scenario == 'timeout' else 30, egress_network=self._private_name,
                        egress_proxy_url='http://skill-egress-proxy:3128'), runtime=runtime, active_root=Path(root))

                    @_audit_run
                    def execute(*, _audit_context=None):
                        _audit_context._runtime_requested = True
                        result = _run(executor.run(record=record, execution_manifest=manifest,
                            input_data=LocalWebSearchRequest(query='acceptance'), audit_context=_audit_context))
                        _audit_context._execution_result = result
                        return result.status, {'skill_operation': {'status': result.status, 'error_code': result.error_code,
                            'error_id': 'a' * 32 if result.status == 'failed' else None, 'next_action': 'retry'}}

                    _, artifact = await asyncio.to_thread(execute, config={'configurable': {'thread_id': 'real-audit'}})
                    operation = artifact['skill_operation']
                    self.assertEqual(operation['error_code'], expected)
                    if scenario in {'success', 'invalid', 'timeout'}:
                        self.assertEqual(operation['cleanup_status'], 'succeeded')
                    else:
                        self.assertEqual(operation['execution_status'], 'not_started')
                        self.assertEqual(operation['cleanup_status'], 'unknown')
                    for _ in range(50):
                        events = await repository.list_operation(operation['operation_id'], None, 100, datetime.now(timezone.utc))
                        if events and events[-1].event_type in {'run_failed', 'run_succeeded'}: break
                        await asyncio.sleep(.1)
                    self.assertEqual(events[-1].event_type, 'run_succeeded' if scenario == 'success' else 'run_failed')
                    self.assertEqual(events[-1].error_code, expected)
                    self.assertEqual({event.thread_id for event in events}, {'real-audit'})
                    if scenario in {'success', 'invalid', 'timeout'}:
                        self.assertIn('cleanup_succeeded', [event.event_type for event in events])
                    else:
                        self.assertNotIn('container_started', [event.event_type for event in events])
                    if expected:
                        self.assertEqual((await repository.find_error('a' * 32, datetime.now(timezone.utc))).error_code, expected)
                    await repository.collection.delete_many({'operation_id': operation['operation_id']})
        finally:
            set_active_writer(None)
            if writer is not None:
                await writer.stop()
            client.close()
