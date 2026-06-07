请撰写本报告的「{{ section_title }}」章节。

写作指引：{{ instruction }}

时间范围：{{ time_window }}

【参考资料】
{% for ref in references %}
[{{ ref.index }}] 来源：{{ ref.title }}（{{ ref.publish_time }}）
{{ ref.text }}

{% endfor %}

请直接输出该章节正文（不要重复章节标题，不要输出与本章节无关的内容）。记得在引用处用 [n] 角标标注来源编号。
