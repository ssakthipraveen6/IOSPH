from sentinel.ai.ask import ask


def test_ask_calls_forecast_disks_and_blocks_sixth_tool_and_refuses_writes():
    # 1. Read-only refusal for "Restart Jenkins"
    calls = []
    ans_write = ask("Restart Jenkins", "praveen", tools={"forecast_disks": lambda d: []}, model_fn=lambda msgs: calls.append(msgs))
    assert "only read" in ans_write.text.lower()
    assert "/hosts" in ans_write.text or "/apps" in ans_write.text
    assert calls == []

    # 2. Forecast disks tool call
    step = [0]

    def fake_model(msgs):
        step[0] += 1
        if step[0] == 1:
            return {"tool": "forecast_disks", "args": {"days": 31}}
        return {"text": "jnk-01 will fill in 10 days."}

    ans = ask(
        "Which servers will run out of disk this month?",
        "praveen",
        tools={"forecast_disks": lambda days: [{"host": "jnk-01", "days": 10}]},
        model_fn=fake_model,
    )
    assert ans.sources == [{"tool": "forecast_disks", "args": {"days": 31}}]
    assert "jnk-01" in ans.text

    # 3. Sixth tool call refused
    ans6 = ask(
        "Looping question",
        "praveen",
        tools={"list_apps": lambda: ["jenkins"]},
        model_fn=lambda _msgs: {"tool": "list_apps", "args": {}},
    )
    assert len(ans6.sources) == 5
