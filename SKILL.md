---
name: "jeesite"
description: "JeeSite快速开发平台文档总索引，内含 ERM 工具脚本。Invoke when user asks about JeeSite documentation, JeeSite 文档子 Skill，或 ERM/ERMaster/.erm 文件的生成、修改、校验。"
---

# JeeSite 文档 Skills 集合

JeeSite 快速开发平台文档 Skills 集合，供 AI Agent 检索和调用。

## 开发规则（生成代码前必读）

JeeSite 源码工程根目录已提供 `AGENTS.md` 开发规则：后端工程与前端工程各一份，内容按工程生效。本 Skill 不再内置或安装规则文件。

| 适用工程 | 规则文件位置 | 必读时机 |
|----------|--------------|----------|
| 后端 `jeesite` | 后端工程根目录 `AGENTS.md` | 生成或修改 Entity、DAO、Mapper XML、Service、Controller、SQL 脚本、配置读取等**所有后端代码之前** |
| 前端 `jeesite-vue` | 前端工程根目录 `AGENTS.md` | 生成或修改 Vue 页面、api、表格/表单、子表等**所有前端代码之前** |

**强制要求**：

1. 动手写代码前，先完整读取当前工程根目录的 `AGENTS.md`；一次改动同时涉及前后端（如新增 CRUD 模块）时，两个工程的 `AGENTS.md` 都要读。
2. 规则优先级最高：与子 Skill 的示例文档冲突时，以 `AGENTS.md` 为准，并在回答中说明取舍。
3. `AGENTS.md` 中的「允许 / 禁止」「反复踩坑点」「自检清单」视为交付前验收项，逐条自查后再回复用户。
4. 不复制、不修改工程内的 `AGENTS.md`；规则由源码工程维护。
5. 按工程生效：后端工程忽略前端规则，前端工程忽略后端规则。

## 使用流程

0. **读取规则**：当前工作区是 JeeSite 工程时，先完整读取该工程根目录的 `AGENTS.md`（见「开发规则」）
1. **匹配 Skill**：根据用户问题，在「Skills 列表」或「快速路由参考」中找到最相关的 skill-name
2. **加载子 Skill**：读取 `references/<skill-name>/SKILL.md` 获取详细文档映射
3. **匹配文档**：在子 Skill 的「文档映射」表中找到最相关的 permalink
4. **获取缓存**：执行 `python3 scripts/cache_docs.py --skill <skill-name> --permalink <permalink>` 脚本，缓存目录为 `references/.cache/<skill-name>/`，不存在时自动回退到 `~/.cache/jeesite/<skill-name>/`
5. **读取内容**：先读 `__00.md` 目录索引文件，了解章节结构，按需读取 `__01.md`~`__NN.md`
6. **回答问题**：缓存文件有效期3天，自动更新缓存，并基于读取的文档内容回答
7. **跨 Skill 场景**：如问题涉及多个领域，可同时加载多个子 Skill（见「跨 Skill 关联」）

> ⚠️ **AI 强制规则**：在执行任何「代码生成」「创建 Entity/DAO/Service/Controller」「修改代码结构」操作之前，**必须**先完整读取当前工程根目录的 `AGENTS.md` 规则，**并**加载 `quick-start` Skill 读取 `/standard/`（开发规范）文档，确认生成代码符合规范约束。详见「开发规则」「跨 Skill 关联」章节。

## Skills 列表

| Skill name     | 名称    | 说明   |
|----------------|---------|---------|
| jeesite        | JeeSite | JeeSite 平台文档总索引  |
| quick-start    | 快速了解    | 平台简介、架构特点、技术选型、功能介绍等基础知识、更新日志、升级方法、**开发规范与编码规范（代码生成必读）** |
| backend-dev    | 后端开发手册  | 安装部署、代码生成、DAO、@Table、数据权限、Shiro等后端开发指南 |
| frontend-vue   | Vue前端手册 | 前端安装、前端CRUD、表单、表格、组件、权限等前端开发指南 |
| frontend-beetl | 经典前端手册  | Beetl视图、Form、DataGrid、JS框架等经典前端开发指南 |
| extend-fun     | 扩展功能专题  | BPM工作流、AI相关、CMS、SSO、OAuth2、定时任务、对象存储、敏感词等扩展功能 |
| cloud-arch     | 云服务技术架构 | SaaS、集群、微服务、分布式事务等云服务架构 |
| erm-tools      | ERM 模型文件工具 | 快速生成表、修改表 *.erm 模型文件 |
| auto-build     | 平台自动配置  | 三类脚本：sys（模块/菜单/字典）、dbm（建表改表索引/实体/联表）、dfm（功能/主子表/界面） |
| support        | 技术支持与服务 | 技术支持服务、版本区别、联系方式 |

## 工具脚本

除文档子 Skill 外，本 Skill 还提供可直接执行的脚本工具：

| 工具 | 位置 | 说明 | 用法 |
|------|------|------|------|
| ERM 文件工具 | `scripts/erm_tools.py` | 生成、增量修改、校验、备份回退 ERMaster 的 `.erm` 文件（ER 图 / 数据库表结构设计图），输出遵循 ERMaster 真实 XML 格式，可直接被 ERMaster 打开 | 详见子 Skill `references/erm-tools/SKILL.md` |
| sys 工具（一类） | `scripts/sys_tools.py` | 登录/登出、创建模块、创建菜单、创建字典、sys 基础数据查询；同时提供公共客户端 `JeeSiteClient`，供其余脚本 import 复用 | 详见子 Skill `references/auto-build/SKILL.md` |
| dbm 工具（二类） | `scripts/dbm_tools.py` | 建表、修改表、索引维护、建实体、维护实体、联表配置 | 同上 |
| dfm 工具（三类） | `scripts/dfm_tools.py` | 建立功能、修改维护功能、主子表关系、动态界面组件配置 | 同上 |
| 一条龙编排 | `scripts/auto_build.py` | 建表 + 建实体 + 建功能，支持按规格回滚 | 同上 |
| 文档缓存 | `scripts/cache_docs.py` | 按 permalink 缓存并读取 JeeSite 文档 | 见「使用流程」第 4 步 |

> ⚠️ **AI 强制规则**：用户提到 ERM、ERMaster、`.erm`、ER 图、数据库表结构设计图，或要求生成/修改/校验 ER 图文件时，
> **必须**先读 `references/erm-tools/SKILL.md`（命令、JSON 规格字段、类型写法、示例），再执行 `python3 scripts/erm_tools.py <子命令> ...`；
> 不要手写 ERM XML。改动前工具会自动备份到 `~/.cache/jeesite-erm-backups/`，出错可用 `restore` 子命令回退。
>
> ⚠️ **AI 强制规则**：用户要求「建表」「创建 XX 系统相关的表」「建模块/菜单/字典」「建表并生成实体/功能」「配主子表关系」时，
> **必须**先读 `references/auto-build/SKILL.md`，再按类别执行 `scripts/sys_tools.py` / `scripts/dbm_tools.py` / `scripts/dfm_tools.py`，
> 需要一条龙时用 `scripts/auto_build.py`；不要手写建表 SQL、不要直接拼接口。归属模块、分类、数据源、列类型等取值先查接口确认，不许臆造。
>
> ⚠️ **AI 强制规则（先方案后执行）**：任何写库命令（`build`、`delete`、`table/entity/index/join/fun/relation/comp` 的 `create`、`update`、`add`、`remove`、
> `module/menu/dict` 的 `add`、`delete`）执行前，**必须**先只读探查、深度思考影响面，输出执行方案（要建/改的对象、影响与风险、将执行的命令、回滚方式），
> 并询问用户是否按方案执行；**用户明确确认后才能执行**，未确认一律不写库。只读命令（`login`、`list`、`tree`、`query`、`show`、`schema`、`--dry-run`）可直接执行。

## 快速路由参考

| 用户问题方向 | 推荐Skill |
|-------------|-----------|
| JeeSite是什么、平台简介、架构特点、技术选型、功能介绍、标准规范、目录结构、参数配置、树表结构、更新日志、升级方法 | quick-start |
| 安装部署、环境搭建、代码生成、DAO、MyBatis、@Table、@Column、数据权限、Service、Shiro、权限认证、工具类、数据库管理、REST API、接口开发、Swagger、后端常见问题 | backend-dev |
| Vue3、前端安装、CRUD、增删改查、BasicForm、BasicTable、表单组件、表格组件、通用组件、前端权限、v-auth、图标Icon、国际化i18n、样式主题、UnoCSS、Less、外部依赖、Vue常见问题 | frontend-vue |
| Beetl、模板引擎、DataGrid、jqGrid、JS工具、经典前端、全栈版、自定义视图、修改登录页、后端国际化 | frontend-beetl |
| BPM工作流、Flowable、AI知识库、RAG、CMS内容管理、消息推送、SSO单点登录、OAuth2认证、作业调度、对象存储、用户类型、可视化大屏、报表设计器、文件管理、文件预览、UniApp移动端、三员管理、敏感词 | extend-fun |
| SaaS多租户、集群部署、负载均衡、高可用、Spring Cloud微服务、Nacos、Gateway、分布式事务Seata、分库分表、读写分离、Spring Boot Admin监控、SkyWalking链路追踪、ELK日志收集 | cloud-arch |
| 技术支持、版本区别、授权、联系方式、商业版、社区版 | support |
| ERM 文件、ERMaster、.erm、ER 图、数据库表结构设计图、生成/修改/校验 ER 图文件 | 子 Skill **erm-tools**（`references/erm-tools/SKILL.md`）+ `scripts/erm_tools.py` |
| 自动建表、创建 XX 系统相关的表、建表并生成实体、建表并生成功能/模块、按需求批量建表 | 子 Skill **auto-build**（`references/auto-build/SKILL.md`）+ `scripts/dbm_tools.py` / `scripts/dfm_tools.py` / `scripts/auto_build.py` |
| 创建模块、创建菜单、创建字典、sys 基础数据查询 | 子 Skill **auto-build** + `scripts/sys_tools.py` |
| 修改表结构、索引维护、维护实体、联表配置、主子表关系、动态界面配置 | 子 Skill **auto-build** + `scripts/dbm_tools.py` / `scripts/dfm_tools.py` |

## 跨 Skill 关联

当用户问题涉及多个领域时，同时加载多个子 Skill：

### 代码生成类（**必须加载规范文档**）

| 场景 | 需要加载的 Skills |
|------|-------------------|
| 代码生成 / 创建实体类 / 建表 | **quick-start** + backend-dev |
| 创建 Vue CRUD 页面 | **quick-start** + backend-dev + frontend-vue |
| 创建 Beetl CRUD 页面 | **quick-start** + backend-dev + frontend-beetl |
| 创建 Service / DAO / Controller | **quick-start** + backend-dev |
| 创建树结构功能 | **quick-start** + backend-dev |
| 主子表（一对多）功能 | **quick-start** + backend-dev |
| 导入导出 Excel | **quick-start** + backend-dev |
| 前端 CRUD 开发 | **quick-start** + frontend-vue（或 frontend-beetl） |
| 自动建表并生成实体/功能 | **auto-build** + **quick-start**（建表规范、编码规范） |

### 通用场景

| 场景 | 需要加载的 Skills |
|------|-------------------|
| 前后端权限控制 | **quick-start** + backend-dev + frontend-vue |
| 微服务 + 分布式事务 | cloud-arch + backend-dev |
| 单点登录 + 权限认证 | extend-fun + backend-dev |
| AI知识库 + CMS | extend-fun + backend-dev |
| 移动端 + REST API | extend-fun + backend-dev |
| 集群 + 安装部署 | cloud-arch + backend-dev |
| 国际化（前后端） | frontend-vue + frontend-beetl |
| 文件管理 + 对象存储 | extend-fun + cloud-arch |
