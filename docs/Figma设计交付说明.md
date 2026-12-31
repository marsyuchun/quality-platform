# Figma 设计交付说明

日期：2026-10-22 · v0.2。仅设计评审，不代表业务服务已实现。当前业务口径见 [产品与技术方案 v0.2](产品与技术方案-v0.2.md)。

## 设计文件

[打开可编辑设计文件](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=3-229)

| 页面 | 入口 |
| --- | --- |
| 云效任务 | [打开页面](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=3-229) |
| 项目管理 | [打开页面](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=449-314) |
| 需求同步任务配置弹框 | [打开设计](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=449-486) |
| 任务执行详情弹框 | [打开设计](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=449-774) |
| 用户管理 | [打开页面](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=3-230) |
| 角色管理 | [打开页面](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=3-231) |
| 系统配置 | [打开页面](https://www.figma.com/design/oTXY01rXTZE1J2M9lUUs7T?node-id=3-232) |

## 设计要点

- 参照用户提供的图片，采用深灰左侧导航和浅色内容区，不设置顶部菜单。
- 六个一级模块始终在左侧；二级菜单缩进、当前页高亮。网页原型支持分组展开与收起，窄屏仍保持左侧结构。
- Figma 画板为 1440 × 1000，左栏宽 240，内容区内边距 40；交互原型根据可用宽度自适应。
- Figma 使用 Noto Sans SC，适配中文编辑；浏览器原型使用系统中文字体栈。
- 复用 Simple Design System 的按钮、输入框和导航组件，配色按项目原型和用户参考图调整。
- 设计文件中的文字、组件和布局均可编辑；不是将整页截图放入画板。
- 系统管理新增项目管理；新项目默认不接入，勾选后进入同步范围，重新获取项目保留人工选择。
- 云效任务改为三行任务列表：项目发现、需求变更同步、关联任务与缺陷同步。需求配置展示三种方式、分页大小、六字段 Cron 和启停。
- 执行详情采用历史批次列表与详情并列布局，展示当次范围、修改窗口、水位、数量、项目分页明细和脱敏日志。
- Figma 共 37 个跨画板连接，覆盖主要左侧菜单及需求任务的配置、执行详情示例。弹框采用独立画板展示叠层效果；历史切换、接入勾选、配置保存、各类任务执行由交互原型演示。Figma 中的历史数值为固定示例。

## 检查结果

五个页面与两个弹框均由原生布局、文字、组件实例构成，没有整页图片填充。新增内容已检查中文字体、画板范围、叠层与截图；弹框遮罩保持背景可辨认。旧版用户、角色、配置页面沿用已检查的内容，并补齐项目管理菜单。

本轮模拟浏览器流程已检查：默认不接入、保留接入选择、三种需求同步范围、合并关联、Cron 基本格式拦截、逐次执行切换和配置快照。真实云效接口、分页容量、失败恢复和调度器尚未实现。

本地预览：

![云效任务 v0.2](../demo/figma-v2-cloud-task.png)

![项目管理](../demo/figma-v2-project-management.png)

![任务配置](../demo/figma-v2-task-config.png)

![执行详情](../demo/figma-v2-execution-detail.png)

旧版截图 `figma-cloud-task.png`、`figma-user-management.png` 保留为 v0.1 历史预览，当前设计以文件链接和 v0.2 截图为准。
