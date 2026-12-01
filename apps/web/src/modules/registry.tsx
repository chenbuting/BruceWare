import type { ComponentType } from "react";

import { AskPage } from "@/pages/AskPage";
import { BidWarePage } from "@/pages/BidWarePage";
import { DataPage } from "@/pages/DataPage";
import { DrivePage } from "@/pages/DrivePage";
import { FilesPage } from "@/pages/FilesPage";
import { HelpPage } from "@/pages/HelpPage";
import { KbPage } from "@/pages/KbPage";
import { ModulesPage } from "@/pages/ModulesPage";
import { PortalPage } from "@/pages/PortalPage";
import { ResumePage } from "@/pages/ResumePage";
import { WardrobePage } from "@/pages/WardrobePage";

/** 模块页面注册表：侧栏点开后嵌进工作区，不另开窗口 */
export type ModulePageEntry = {
  title: string;
  desc?: string;
  wide?: boolean;
  fill?: boolean;
  page: ComponentType;
};

export const MODULE_PAGES: Record<string, ModulePageEntry> = {
  help: {
    title: "帮助",
    desc: "底座、公共模块和功能模块怎么用。",
    wide: true,
    page: HelpPage,
  },
  hub: {
    title: "模块",
    desc: "开启或关闭功能，并决定要不要固定在侧栏。",
    wide: true,
    page: ModulesPage,
  },
  portal: {
    title: "网站入口",
    desc: "收藏常用网站，可分类、可搜索。点名称在新标签打开。",
    wide: true,
    page: PortalPage,
  },
  resume: {
    title: "简历",
    desc: "保存简历，用 AI 分析和打字模拟面试。先在设置里配好 AI。",
    wide: true,
    page: ResumePage,
  },
  wardrobe: {
    title: "衣橱",
    desc: "上传衣服照片，AI 抠单件、试穿和搭配。先在设置里配好 AI。",
    wide: true,
    page: WardrobePage,
  },
  kb: {
    title: "知识库",
    desc: "多个库整理资料，可提问，可选 Wiki 和回答规则。",
    wide: true,
    fill: true,
    page: KbPage,
  },
  files: {
    title: "文件",
    desc: "管理本机或服务器上的文件夹。先在设置里指定一边或两边。",
    wide: true,
    page: FilesPage,
  },
  data: {
    title: "数据",
    desc: "查看和改数据库里的表。新表会自动出现。向量和路径只能看。删除只去记录。",
    wide: true,
    fill: true,
    page: DataPage,
  },
  ask: {
    title: "问数",
    desc: "用一句话查自己新建的表。只查，不改数据。",
    wide: true,
    fill: true,
    page: AskPage,
  },
  bidware: {
    title: "BidWare",
    desc: "按招标文件写整套标书。打开页面才会启动，在模块里关闭会停掉。",
    wide: true,
    fill: true,
    page: BidWarePage,
  },
  drive: {
    title: "网盘",
    desc: "对接百度网盘，浏览、上传、下载、改名和删除。以后还能加别的盘。",
    wide: true,
    page: DrivePage,
  },
};

export function getModulePage(id: string): ModulePageEntry | undefined {
  return MODULE_PAGES[id];
}
