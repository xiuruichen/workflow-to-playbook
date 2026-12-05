from playbook import mlsim


def test_runs_are_deterministic():
    assert mlsim.make_runs(20, "T4", 1) == mlsim.make_runs(20, "T4", 1)


def test_senior_t1_recovers_threshold_and_beats_junior():
    s = mlsim.evaluate_cell("T1", "senior", n=60, seed=0)
    j = mlsim.evaluate_cell("T1", "junior", n=60, seed=0)
    assert s["agrees_with_senior_truth"] >= 0.9
    assert s["agrees_with_persona"] > j["agrees_with_persona"]


def test_hidden_fact_leaves_unexplained_decisions():
    t2 = mlsim.evaluate_cell("T2", "senior", n=60, seed=0)
    t3 = mlsim.evaluate_cell("T3", "senior", n=60, seed=0)
    assert t3["unexplained"] > t2["unexplained"]


def test_agents_md_has_ask_boundary():
    md = mlsim.agents_md("T2", "senior")
    assert md.startswith("# Training-run triage judgment") and "Ask a human first" in md
