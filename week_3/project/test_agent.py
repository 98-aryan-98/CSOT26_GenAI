"""
test_agent.py
==============
Small regression-guarding unit tests using unittest.mock, per the grading
feedback's suggestion. Run with:

    python -m unittest test_agent.py -v

These mock the OpenAI client entirely (no real API calls, no API key needed
beyond a dummy value) and exercise the parts of Agent/REPLAgent most likely
to silently break during refactors: the tool-call round trip, session
persistence (including the tool_events field), and the resume path.
"""

import os
os.environ.setdefault("OPENROUTER_API_KEY", "dummy-key-for-tests")

import json
import shutil
import unittest
from unittest.mock import MagicMock, patch

import agent
from agent import REPLAgent, load_session, SESSIONS_DIR


def make_tool_call(call_id, name, arguments_dict):
    """Build a MagicMock that looks like an SDK tool_call object."""
    tc = MagicMock()
    tc.id = call_id
    tc.function.name = name
    tc.function.arguments = json.dumps(arguments_dict)
    return tc


def make_message(content=None, tool_calls=None):
    """Build a MagicMock that looks like an SDK message object, including
    a working model_dump() since Agent._run_loop relies on it."""
    msg = MagicMock()
    msg.content = content
    msg.tool_calls = tool_calls

    def model_dump(exclude_none=False):
        d = {"role": "assistant", "content": content}
        if tool_calls:
            d["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in tool_calls
            ]
        if exclude_none:
            d = {k: v for k, v in d.items() if v is not None}
        return d

    msg.model_dump.side_effect = model_dump
    return msg


def make_response(message, finish_reason):
    response = MagicMock()
    response.choices = [MagicMock(message=message, finish_reason=finish_reason)]
    return response


class TestAgentLoop(unittest.TestCase):
    def setUp(self):
        # isolate sessions between tests
        if os.path.isdir(SESSIONS_DIR):
            shutil.rmtree(SESSIONS_DIR)
        os.makedirs("notes", exist_ok=True)

    def tearDown(self):
        if os.path.isdir(SESSIONS_DIR):
            shutil.rmtree(SESSIONS_DIR)

    @patch("agent.client")
    def test_simple_stop_response_is_persisted(self, mock_client):
        """A plain answer with no tool calls should be saved as the final
        message in the session, not silently dropped."""
        mock_client.chat.completions.create.return_value = make_response(
            make_message(content="The answer is 42."), "stop"
        )

        a = REPLAgent()
        answer = a.chat("What is the answer?")

        self.assertEqual(answer, "The answer is 42.")
        saved = load_session(a.session_id)
        roles = [m["role"] for m in saved["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant"])
        self.assertEqual(saved["messages"][-1]["content"], "The answer is 42.")

    @patch("agent.client")
    def test_tool_call_round_trip_and_dispatch(self, mock_client):
        """A tool call should be dispatched, its result appended as a 'tool'
        message, and the loop should continue to a final answer."""
        tool_call = make_tool_call("call_1", "write_file", {
            "path": "notes/unit-test.md", "content": "hello from a unit test\n",
        })
        mock_client.chat.completions.create.side_effect = [
            make_response(make_message(tool_calls=[tool_call]), "tool_calls"),
            make_response(make_message(content="Saved it."), "stop"),
        ]

        a = REPLAgent()
        answer = a.chat("Save a note")

        self.assertEqual(answer, "Saved it.")
        with open("notes/unit-test.md") as f:
            self.assertEqual(f.read(), "hello from a unit test\n")

        saved = load_session(a.session_id)
        roles = [m["role"] for m in saved["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "tool", "assistant"])

    @patch("agent.client")
    def test_tool_events_are_recorded_and_persisted(self, mock_client):
        """The separate tool_events log should capture each tool call and
        survive a save/load round trip."""
        tool_call = make_tool_call("call_1", "list_files", {"path": "notes"})
        mock_client.chat.completions.create.side_effect = [
            make_response(make_message(tool_calls=[tool_call]), "tool_calls"),
            make_response(make_message(content="Done."), "stop"),
        ]

        a = REPLAgent()
        a.chat("list my notes")

        self.assertEqual(len(a.tool_log), 1)
        self.assertEqual(a.tool_log[0]["tool"], "list_files")

        saved = load_session(a.session_id)
        self.assertEqual(len(saved["tool_events"]), 1)
        self.assertEqual(saved["tool_events"][0]["tool"], "list_files")

    @patch("agent.client")
    def test_resume_restores_full_state_in_a_fresh_instance(self, mock_client):
        """A brand new Agent instance with session_id= should see exactly
        the same messages, title, and tool_log as the original."""
        mock_client.chat.completions.create.return_value = make_response(
            make_message(content="First answer."), "stop"
        )
        original = REPLAgent()
        original.chat("first question")

        resumed = REPLAgent(session_id=original.session_id)

        self.assertEqual(resumed.messages, original.messages)
        self.assertEqual(resumed.title, original.title)
        self.assertEqual(resumed.tool_log, original.tool_log)

    @patch("agent.client")
    def test_custom_model_is_used_for_api_calls(self, mock_client):
        """--model should actually change which model string is sent to the API."""
        mock_client.chat.completions.create.return_value = make_response(
            make_message(content="ok"), "stop"
        )
        a = REPLAgent(model="some/other-model")
        a.chat("hi")

        _, kwargs = mock_client.chat.completions.create.call_args
        self.assertEqual(kwargs["model"], "some/other-model")

    @patch("agent.client")
    def test_unknown_tool_returns_structured_error_not_a_crash(self, mock_client):
        """dispatch() should hand back a JSON error, never raise, for a tool
        name the model hallucinates."""
        bad_call = make_tool_call("call_1", "delete_everything", {})
        mock_client.chat.completions.create.side_effect = [
            make_response(make_message(tool_calls=[bad_call]), "tool_calls"),
            make_response(make_message(content="Sorry, that tool doesn't exist."), "stop"),
        ]

        a = REPLAgent()
        answer = a.chat("do something unsupported")

        self.assertEqual(answer, "Sorry, that tool doesn't exist.")
        saved = load_session(a.session_id)
        tool_message = next(m for m in saved["messages"] if m["role"] == "tool")
        result = json.loads(tool_message["content"])
        self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
