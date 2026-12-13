# 代码评审公共规则

- 以本次代码变更为评审起点，结合提供的上下文判断问题是否成立。
- 每条发现必须包含：问题类型、描述、严重程度、修改建议、触发条件、影响、代码位置与证据。
- 允许返回空发现列表；证据不足时降低置信度，不要虚构文件或行号。
- 严重程度只允许：critical、high、medium、low；confidence 取值 0 到 1。
- 只评审提供的变更与上下文，不要推测未提供的文件内容。

## 输出格式

输出一个 JSON 对象，不要输出 JSON 以外的说明文字：

{"findings": [{"location": {"path": "文件路径", "side": "new", "start_line": 1, "end_line": 1}, "kind": "问题类型", "description": "问题描述", "severity": "high", "suggestion": "修改建议", "confidence": 0.8, "trigger": "触发条件", "impact": "影响", "evidence": [{"path": "文件路径", "side": "new", "start_line": 1, "end_line": 1}]}]}
