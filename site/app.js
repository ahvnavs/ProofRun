(() => {
  const states = {
    baseline: {
      title: "Scenario 1: Stable baseline (simulated)",
      text: [
        "Plan: demo-app (schema 1.0)",
        "Verdict: PASSED",
        "  [PASS] build       (req, exit=0, 0.142s)",
        "  [PASS] unit-tests  (req, exit=0, 0.418s)",
        "  [PASS] integration (req, exit=0, 0.305s)",
        "",
        "Baseline: stable (registered)",
        "Gate verdict: PASS — all required checks passed",
      ].join("\n"),
    },
    regression: {
      title: "Scenario 2: Introduced regression (simulated)",
      text: [
        "Plan: demo-app (schema 1.0)",
        "Verdict: FAILED",
        "  [PASS] build       (req, exit=0, 0.140s)",
        "  [PASS] unit-tests  (req, exit=0, 0.412s)",
        "  [FAIL] integration (req, exit=1, 0.299s)",
        "    stderr: AssertionError: expected status 200, got 500",
        "",
        "Compare vs baseline 'stable':",
        "  [NEWLY_FAILING] integration (req, PASS -> FAIL)",
        "Gate verdict: FAIL — 1 newly failing comparable required check",
      ].join("\n"),
    },
    fix: {
      title: "Scenario 3: Defect corrected (simulated)",
      text: [
        "Plan: demo-app (schema 1.0)",
        "Verdict: PASSED",
        "  [PASS] build       (req, exit=0, 0.138s)",
        "  [PASS] unit-tests  (req, exit=0, 0.409s)",
        "  [PASS] integration (req, exit=0, 0.301s)",
        "",
        "Compare vs failing run:",
        "  [NEWLY_PASSING] integration (req, FAIL -> PASS)",
        "Gate verdict: PASS — no newly failing comparable required checks",
      ].join("\n"),
    },
  };

  const simMeta = document.getElementById("sim-meta");
  const simOutput = document.getElementById("sim-output");
  function setStep(key) {
    const s = states[key] || states.baseline;
    if (simMeta) simMeta.textContent = s.title;
    if (simOutput) simOutput.textContent = s.text;
  }
  setStep("baseline");

  document.querySelectorAll("[data-step]").forEach((btn) => {
    btn.addEventListener("click", () => setStep(btn.getAttribute("data-step")));
  });

  const themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const root = document.documentElement;
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      themeBtn.textContent = next === "dark" ? "Light" : "Dark";
    });
  }

  const copyBtn = document.getElementById("copy-install");
  const installCmd = document.getElementById("install-cmd");
  if (copyBtn && installCmd) {
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(installCmd.textContent || "");
        copyBtn.textContent = "Copied";
        setTimeout(() => { copyBtn.textContent = "Copy"; }, 1500);
      } catch {
        copyBtn.textContent = "Select manually";
      }
    });
  }
})();
