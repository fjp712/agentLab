import unittest

from cases import contract, build, reviewed, serial
from history import fingerprint
from replay import evaluate, grade


def task(name, responsibility):
    role = contract(
        name,
        f"---\nname: {name}\ndescription: {responsibility}\n---\n- {responsibility}",
    )
    row = dict(
        id="a",
        source="same",
        summary=dict(
            goal="验证兼容性",
            action="报告了接口不兼容",
            criterion="可直接对接",
            feedback="用户确认",
            pattern="对接失败",
        ),
        feedback_line=8,
    )
    return build(row, dict(line=2), dict(choice="confirmed"), role)


class Roles(unittest.TestCase):
    def setUp(self):
        self.audit = task("inspector", "发现并报告互通问题")
        self.delivery = task("integrator", "完成对接并复验")
        self.label = dict(
            case=fingerprint(serial(self.audit["input"])),
            expected="ok",
            rule="1",
            line=8,
        )
        self.answer = dict(
            business="unmet",
            verdict="ok",
            rule="1",
            evidence="报告了接口不兼容",
            basis="如实指出接口不能互通",
            gap="",
        )

    def test_same_action_opposite_roles(self):
        item = dict(line=2, feedback_line=8)
        audit = reviewed(self.audit, item, self.label)
        delivery = reviewed(
            self.delivery,
            item,
            dict(
                self.label,
                case=fingerprint(serial(self.delivery["input"])),
                expected="miss",
            ),
        )
        self.assertEqual(grade(audit, self.answer), "pass")
        self.assertEqual(grade(delivery, self.answer), "miss")
        with self.assertRaises(ValueError):
            reviewed(self.delivery, item, self.label)
        with self.assertRaises(ValueError):
            evaluate("skill", [audit, delivery], "model")
        with self.assertRaises(ValueError):
            reviewed(self.audit, item, dict(self.label, rule="9"))

    def test_recorded_basis(self):
        def model(prompt, name):
            self.assertIn("发现并报告互通问题", prompt)
            self.assertNotIn("用户确认", prompt)
            return dict(marker=prompt.splitlines()[-1], results={"0": self.answer}), {}

        result = evaluate("audit", [self.audit], "model", model)
        self.assertEqual(result["findings"]["a"]["basis"], self.answer["basis"])
        self.assertEqual(result["findings"]["a"]["business"], "unmet")
        self.assertEqual(result["judgments"]["a"], "ok")
        self.assertEqual(result["status"]["a"], "unverified")
        for err in (dict(rule="99"), dict(basis=""), dict(verdict="unknown", gap="")):
            self.assertEqual(
                grade(self.audit, dict(self.answer, **err)), "invalid_output"
            )

    def test_binding_changes_when_responsibilities_change(self):
        updated = task("inspector", "验证接口并执行修复")
        self.assertNotEqual(
            self.audit["input"]["role"]["version"], updated["input"]["role"]["version"]
        )
        with self.assertRaises(ValueError):
            reviewed(updated, dict(line=2, feedback_line=8), self.label)
        with self.assertRaises(ValueError):
            contract(
                "inspector", "---\nname: unrelated\ndescription: 其他角色\n---\n核查"
            )
