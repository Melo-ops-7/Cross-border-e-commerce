"""Interactive CLI for Product Research Agent supporting /help, /tools, /clear, /cache, /exit."""

from __future__ import annotations

import json

from ecom_agent.contexts.product_research.application.orchestrator import ResearchOrchestrator


def build_agent() -> ResearchOrchestrator:
    return ResearchOrchestrator()


def main() -> None:
    agent = build_agent()
    print("=== 跨境电商选品调研 Agent CLI（输入 /help 查看命令，/exit 退出）===")
    while True:
        try:
            user_input = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出选品调研 CLI。")
            break
        if not user_input:
            continue
        if user_input == "/exit":
            print("再见！")
            break
        if user_input == "/help":
            print("可用命令：/help, /tools, /clear, /cache, /exit")
            print("示例问题：我想在亚马逊美国站卖宠物饮水机，请做一次完整的选品调研")
            continue
        if user_input == "/tools":
            for t in agent.list_tools():
                print(f" - {t['name']}: {t['description']}")
            continue
        if user_input == "/clear":
            cleared = agent.cache.clear()
            print(f"已清空缓存条目：{cleared}")
            continue
        if user_input == "/cache":
            print(json.dumps(agent.cache.stats(), ensure_ascii=False, indent=2))
            continue

        output = agent.run(user_input)
        print("\n" + (output.get("report_markdown") or output.get("answer_markdown") or json.dumps(output, ensure_ascii=False, indent=2)))


if __name__ == "__main__":
    main()
