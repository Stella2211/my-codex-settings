"""Run with: uv run --no-project --with tomlkit==0.15.1 python -m unittest -v"""
import argparse
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tomlkit
import install


class InstallerTests(unittest.TestCase):
    def args(self, home, dry=False):
        return argparse.Namespace(codex_home=home, dry_run=dry, skip_agent_browser=True)

    def test_merge_backup_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            original = '# local comment\nmodel = "old"\n[features]\nmulti_agent_v2 = true\n[mcp_servers.local]\ncommand = "local-tool"\n[mcp_servers.local.env]\nTOKEN = "fixture-only"\n'
            (home / 'config.toml').write_text(original)
            (home / 'AGENTS.md').write_text('Keep my local guidance.\n')
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
                first = {name: (home / name).read_text(encoding="utf-8") for name in ['AGENTS.md', 'config.toml']}
                install.install(self.args(home))
            self.assertEqual(first, {name: (home / name).read_text(encoding="utf-8") for name in first})
            config = tomlkit.parse(first['config.toml'])
            self.assertTrue(config['features']['multi_agent_v2']['enabled'])
            self.assertEqual(config['features']['multi_agent_v2']['min_wait_timeout_ms'], 120000)
            self.assertEqual(config['mcp_servers']['local']['env']['TOKEN'], 'fixture-only')
            self.assertIn('# local comment', first['config.toml'])
            self.assertIn('Keep my local guidance.', first['AGENTS.md'])
            self.assertEqual(first['AGENTS.md'].count(install.BEGIN_MARKER), 1)
            self.assertNotIn('model_instructions_file', config)
            if not install.is_windows():
                self.assertEqual((home / 'config.toml').stat().st_mode & 0o777, 0o600)
            backups = list((home / install.BACKUP_DIR_NAME).glob('*/config.toml'))
            self.assertEqual(len(backups), 2)
            self.assertIn(original, [p.read_text(encoding="utf-8") for p in backups])

    def test_fresh_dry_run_does_not_create_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'absent'
            with patch.object(install, 'run_agent_browser_install') as run, contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home, dry=True))
                run.assert_not_called()
            self.assertFalse(home.exists())

    def test_reversed_markers_rejected_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            original = install.END_MARKER + '\n' + install.BEGIN_MARKER
            (home / 'AGENTS.md').write_text(original)
            with self.assertRaises(install.InstallerError):
                install.install(self.args(home, dry=True))
            self.assertEqual((home / 'AGENTS.md').read_text(encoding="utf-8"), original)
            self.assertFalse((home / 'config.toml').exists())

    def test_inline_table_preserves_unrelated_settings(self):
        source = tomlkit.parse('[features.multi_agent_v2]\nmin_wait_timeout_ms = 120000\n')
        local = tomlkit.parse('features = { multi_agent_v2 = { enabled = true, max_wait_timeout_ms = 3600000 } }\n')
        result = install.merged_config(source, local)
        self.assertTrue(result['features']['multi_agent_v2']['enabled'])
        self.assertEqual(result['features']['multi_agent_v2']['max_wait_timeout_ms'], 3600000)
        tomlkit.parse(tomlkit.dumps(result))

    def test_install_preserves_mcp_servers_split_across_config(self):
        original = (
            '[mcp_servers.local]\ncommand = "local-tool"\n'
            '[mcp_servers.local.env]\nTOKEN = "fixture-only"\n'
            '[desktop]\nlocal_setting = true\n'
            '[mcp_servers.agent-browser]\ncommand = "old-agent-browser"\ntimeout = 30\n'
            '[projects.fixture]\ntrust_level = "trusted"\n'
            '[mcp_servers.other]\ncommand = "other-tool"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home / "config.toml"
            path.write_text(original, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
                first = path.read_text(encoding="utf-8")
                install.install(self.args(home))
            self.assertEqual(path.read_text(encoding="utf-8"), first)
            config = tomlkit.parse(first).unwrap()
            self.assertEqual(config["mcp_servers"], {
                "local": {"command": "local-tool", "env": {"TOKEN": "fixture-only"}},
                "agent-browser": {"command": "agent-browser", "args": ["mcp"], "timeout": 30},
                "other": {"command": "other-tool"},
            })
            self.assertTrue(config["desktop"]["local_setting"])
            self.assertEqual(config["projects"]["fixture"]["trust_level"], "trusted")

    def test_browser_uses_resolved_command(self):
        with patch.object(install, 'is_windows', return_value=False), patch.object(install.shutil, 'which', side_effect=lambda name: '/bin/bun' if name == 'bun' else '/bin/agent-browser'), patch.object(install.subprocess, 'run') as run:
            self.assertEqual(install.run_agent_browser_install(), '/bin/agent-browser')
            self.assertEqual(run.call_args_list[1].args[0], ['/bin/agent-browser', 'install'])
            self.assertFalse(run.call_args_list[0].kwargs['shell'])

    def test_windows_uses_full_access_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(install, 'is_windows', return_value=True):
            home = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
            config = tomlkit.parse((home / 'config.toml').read_text(encoding="utf-8"))
            self.assertEqual(config['sandbox_mode'], 'danger-full-access')
            self.assertEqual(config['approval_policy'], 'on-request')
            self.assertEqual(config['approvals_reviewer'], 'auto_review')

    def test_removes_only_managed_legacy_prompt_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            legacy = home / 'model-instructions-long-waits.md'
            legacy.write_text('managed prompt')
            (home / 'config.toml').write_text(f'model_instructions_file = "{legacy.as_posix()}"\ncustom_setting = true\n')
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
            config = tomlkit.parse((home / 'config.toml').read_text(encoding="utf-8"))
            self.assertNotIn('model_instructions_file', config)
            self.assertTrue(config['custom_setting'])
            self.assertFalse(legacy.exists())
            self.assertTrue(list((home / install.BACKUP_DIR_NAME).glob('*/model-instructions-long-waits.md')))

    def test_preserves_custom_model_instructions_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            legacy = home / 'model-instructions-long-waits.md'
            legacy.write_text('custom prompt')
            (home / 'config.toml').write_text('model_instructions_file = "/custom/prompt.md"\n')
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
            config = tomlkit.parse((home / 'config.toml').read_text(encoding="utf-8"))
            self.assertEqual(config['model_instructions_file'], '/custom/prompt.md')
            self.assertTrue(legacy.exists())

    def test_windows_skips_unavailable_fchmod(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(install.os, 'fchmod', None, create=True):
            path = Path(tmp) / 'config.toml'
            install.atomic_write(path, 'value = true\n', 0o600)
            self.assertEqual(path.read_text(encoding="utf-8"), 'value = true\n')

    def test_windows_browser_commands_use_shell(self):
        with patch.object(install, 'is_windows', return_value=True), patch.object(install.shutil, 'which', side_effect=lambda name: 'C:\\bin\\bun.exe' if name == 'bun' else 'C:\\bin\\agent-browser.cmd'), patch.object(install.subprocess, 'run') as run:
            self.assertEqual(install.run_agent_browser_install(), 'C:\\bin\\agent-browser.cmd')
            self.assertTrue(run.call_args_list[0].kwargs['shell'])
            self.assertTrue(run.call_args_list[1].kwargs['shell'])

    def test_posix_keeps_workspace_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(install, 'is_windows', return_value=False):
            home = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                install.install(self.args(home))
            config = tomlkit.parse((home / 'config.toml').read_text(encoding="utf-8"))
            self.assertEqual(config['sandbox_mode'], 'workspace-write')


if __name__ == '__main__':
    unittest.main()
