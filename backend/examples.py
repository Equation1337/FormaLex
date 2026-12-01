"""First-launch examples. All sources are original demonstration notes."""
def add_examples(engine):
    examples = [
        ("城市绿地与公共生活", "研究综述", "梳理日常观察，讨论街区绿地如何成为邻里共享的公共空间。",
         [("街区观察手记.md", "示例观察记录。傍晚，树荫下的长椅既供居民停留，也为陌生人之间的简短交谈创造机会。观察只覆盖一次散步，不能推广至整个街区。"),
          ("空间要素清单.txt", "示例空间清单。记录座椅朝向、遮阴、步行入口与通道连续性。比较时应注明观察时段。"),
          ("写作提纲.md", "示例提纲。用一个场景引出问题，再分别讨论停留条件与邻里交往，单列观察局限。")]),
        ("可持续包装设计研究", "设计研究", "整理材料、结构与回收路径，建立包装方案的比较框架。",
         [("设计简报.md", "这是示例设计简报。比较两种包装原型的用材、拆解步骤和重复使用场景。")]),
        ("口述史访谈提纲", "访谈提纲", "围绕街区记忆，准备开放式访谈问题和资料整理规则。", [])]
    # Create the featured project last so it appears first in recency order.
    for index in (2, 1, 0):
        title, kind, description, sources = examples[index]
        project = engine.create_project(title, description, kind)
        pid = project["id"]
        for name, source in sources:
            engine.add_source(pid, name, source, name.rsplit(".", 1)[-1])
        if index == 0:
            v1 = "# 城市绿地与公共生活\n\n## 问题与观察\n\n街区中的小片绿地如何支持公共生活？本文以一次散步观察为起点，讨论空间条件与居民停留之间的联系。\n\n## 停留的条件\n\n树荫、座椅与便利的入口构成相互关联的停留条件。[S1][S2]"
            v2 = v1 + "\n\n## 从短暂停留到邻里交往\n\n观察手记记录了长椅旁的一次短谈。[S1] 这个片段提示我们关注座位朝向、步行路线与相遇机会。后续可在不同时段重复观察，比较同一地点的使用方式。\n\n## 观察边界\n\n材料仅包括一次观察和一份空间清单，尚不足以推断因果关系。后续访谈应记录居民自己的解释。\n\n## 资料索引\n\n[S1] 街区观察手记（示例）\n\n[S2] 空间要素清单（示例）"
            engine.add_message(pid, "根据导入的观察手记起草一份短篇研究综述，保留资料编号，并说明观察局限。")
            engine.save_draft(pid, v1, "初稿 · 问题与观察")
            engine.save_draft(pid, v2, "补充邻里交往与观察边界")
            engine.add_message(pid, "示例稿已整理为两个版本。审阅时可以比较新增的观察边界，并核对文末资料索引。", "assistant")
        # Example metadata is local to this workspace and never a system prompt.
        yield pid, kind
