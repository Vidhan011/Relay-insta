import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from relay import codex_runtime, intelligence_models, mcp_server


class CodexRuntimeTests(unittest.TestCase):
    def test_codex_passes_image_and_uses_cli_reported_usage(self):
        class Process:
            returncode=0

            def communicate(self,prompt,timeout):
                self.assertions(prompt,timeout)
                return "\n".join(json.dumps(event) for event in (
                    {"type":"thread.started","thread_id":"fixture-thread"},
                    {"type":"turn.completed","usage":{"input_tokens":800,"output_tokens":37,"cached_input_tokens":20}},
                )),""

            def assertions(self,prompt,timeout):
                assert "Do not call tools" in prompt
                assert timeout==100

        with tempfile.TemporaryDirectory() as folder:
            image=Path(folder)/"test.jpg"
            Image.new("RGB",(30,30),"red").save(image)
            img=intelligence_models.image_part(image)
            def launch(command,**kwargs):
                self.assertEqual(("read-only","never"),(command[command.index("--sandbox")+1],command[command.index("-a")+1]))
                attached=Path(command[command.index("--image")+1])
                self.assertEqual(b"\xff\xd8",attached.read_bytes()[:2])
                self.assertNotIn("META_APP_SECRET",kwargs["env"])
                schema=json.loads(Path(command[command.index("--output-schema")+1]).read_text())
                self.assertEqual(["description"],schema["required"])
                Path(command[command.index("--output-last-message")+1]).write_text('{"description":"Red square"}')
                return Process()
            with patch.dict(os.environ,{"RELAY_INTEL_RUNTIME":"codex","META_APP_SECRET":"test-secret"}), \
                 patch.object(codex_runtime,"executable",return_value="/bin/codex"), \
                 patch.object(subprocess,"Popen",side_effect=launch):
                output,usage=intelligence_models.call_model("fixture-model","Inspect",[img])
        self.assertEqual("Red square",output["description"])
        self.assertEqual(("llm","codex_exec",837),(usage["engine"],usage["runtime"],usage["tokens"]))
        self.assertEqual(20,usage["cached_prompt_tokens"])

    def test_mcp_only_offers_simulation_mutations(self):
        result=mcp_server.dispatch("initialize",{"protocolVersion":"2025-06-18"})
        self.assertEqual("2025-06-18",result["protocolVersion"])
        listing=mcp_server.dispatch("tools/list",{})["tools"]
        mutations={tool["name"] for tool in listing if not tool["annotations"]["readOnlyHint"]}
        self.assertEqual({"relay_create_experiment","relay_add_lab_post","relay_control_experiment"},mutations)
        blocked=mcp_server.dispatch("tools/call",{"name":"relay_add_lab_post",
            "arguments":{"experiment_id":"../live","agent_id":"agent-a","title":"Sample","caption":"Text"}})
        self.assertTrue(blocked["isError"])

    def test_chatgpt_mode_never_passes_api_credentials_to_cli(self):
        with patch.dict(os.environ,{"RELAY_CODEX_AUTH":"chatgpt","RELAY_CODEX_API_KEY":"fixture-project-key",
                                      "OPENAI_API_KEY":"fixture-other-key","CODEX_API_KEY":"fixture-cli-key"}):
            env=codex_runtime.launch_env()
        for key in ("RELAY_CODEX_API_KEY","OPENAI_API_KEY","CODEX_API_KEY"):
            self.assertNotIn(key,env)
