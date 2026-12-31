---
name: "auto-build"
description: "JeeSite 平台自动化配置工具集：sys（模块/菜单/字典/登录/基础数据）、dbm（建表/改表/索引/实体/联表）、dfm（功能/主子表关系/动态界面）。Invoke when user asks to 自动建表、建模块、建菜单、建字典、建实体、建功能、配主子表或维护这些平台数据。"
---

# 平台自动化配置（auto-build）

一套按职责拆分的命令行工具，直接调用 JeeSite 后端接口，完成从「系统基础数据」到「数据库建模」再到「数据功能」的平台配置。

| 类别 | 脚本 | 覆盖能力 |
| --- | --- | --- |
| 公共 | 由 `scripts/sys_tools.py` 提供 | 登录、会话 Cookie、JSON 请求、字典/模块/分类查询、各对象接口封装（一类脚本兼作公共模块，其余脚本 import 复用） |
| 一类 sys | `scripts/sys_tools.py` | 登录/登出、创建模块、创建菜单、创建字典、sys 基础数据查询；并对外提供 `JeeSiteClient` 公共客户端 |
| 二类 dbm | `scripts/dbm_tools.py` | 建表、修改表、索引维护、建实体、维护实体、联表配置、表/实体查询与删除 |
| 三类 dfm | `scripts/dfm_tools.py` | 建立功能、修改维护功能、功能关联实体（主子表）、动态界面组件配置 |
| 编排 | `scripts/auto_build.py` | 一条龙：建表 + 建实体 + 建功能，并支持按规格回滚 |

命令都在 jeesite skill 根目录执行，脚本位于 `scripts/`，`references/auto-build/SKILL.md` 即本文档。

## 0. 铁律：先出方案，确认后执行

本节是硬约束，优先级高于后面任何命令示例。**未经用户明确确认，不得执行任何写库命令。**

### 0.1 可直接执行（只读）

`login`、`logout`、各类 `list` / `tree` / `query`、`comp show`、`auto_build schema`、`dict types` / `dict list`，以及任何带 `--dry-run` 的命令。

### 0.2 必须先确认（写库）

| 脚本 | 写操作 |
| --- | --- |
| `sys_tools.py` | `module add` / `delete`、`menu add` / `delete`、`dict add-type` / `add-data` |
| `dbm_tools.py` | `table create` / `update` / `delete`、`index add` / `delete`、`entity create` / `update` / `delete`、`join add` / `remove` |
| `dfm_tools.py` | `fun create` / `update` / `delete`、`relation add` / `remove`、`comp add` / `config` |
| `auto_build.py` | `build`、`delete` |

### 0.3 标准流程

1. **理解需求**：确认业务对象、表数量、是否树表 / 主子表 / 联表、是否要同步建模块、菜单、字典。
2. **深度思考影响面**：命名是否与现有表 / 实体 / 功能冲突、归属模块与分类是否存在、是否改动已有表结构、是否需要索引、回滚代价。
3. **只读探查**：跑 `dict`、`table list`、`entity list`、`fun list` 核对这些取值，不许凭记忆臆造。
4. **输出方案**，用表格写清要建什么、影响什么：

   | 方案项 | 内容 |
   | --- | --- |
   | 数据表 | 表名、中文名、关键列（名称 / 类型 / 是否必填） |
   | 数据实体 | 实体名、实体标签、实体类型 |
   | 数据功能 | 功能编码、功能标题、权限标识、模板分类 |
   | 其他对象 | 模块、菜单、字典、索引、联表、主子表关系 |
   | 影响与风险 | 新建还是改动已有对象、是否执行 DDL、是否可逆 |
   | 将执行的命令 | 按顺序列出，含 `--spec` 文件路径 |
   | 回滚方式 | 对应的 `delete` 命令或反向规格 |

5. **等待确认**：把方案发给用户，明确询问「按方案执行 / 只 dry-run 看一眼 / 调整方案 / 取消」，用 AskUserQuestion 等方式取得明确答复。**没有得到答复就停在这里，不要继续。**
6. **确认后执行**：先 `--dry-run` 复核负载，再真跑；执行完按方案逐项复核（表状态、实体属性、功能编码），并给出回滚命令。

### 0.4 过程中的边界

- 用户只确认了部分表，就只做确认过的部分，不要顺手补齐。
- 需求变了重新出方案，不要沿用旧规格继续跑。
- 服务地址、账号、目标库不确定时先问，不要猜着执行。
- 写操作前先确认是否在测试库，生产库一律要求用户二次确认。

## 1. 前置条件

| 项 | 默认值 | 覆盖方式 |
| --- | --- | --- |
| 服务地址 | `http://127.0.0.1:3100/js/a` | `--base` 或环境变量 `JS_ADMIN_BASE` |
| 登录账号 | `system` | `--username` 或 `JS_USERNAME` |
| 登录密码 | `admin` | `--password` 或 `JS_PASSWORD` |
| 所需权限 | 对应功能的 edit 权限，如 `sys`、`dbm`、`dfm` | 超管默认具备 |

脚本自动登录拿会话，会话过期会自动重登并重试一次；接口统一带 `x-ajax: json` 头（缺了会拿到 HTML 页面）。

## 2. 一类：sys（系统基础数据）

> `list` / `tree` / `query` 可直接执行；`add` / `delete` 是写操作，须按第 0 章先出方案并取得用户确认。

```bash
python3 scripts/sys_tools.py login                        # 登录并输出当前用户
python3 scripts/sys_tools.py logout                       # 登出
python3 scripts/sys_tools.py module list                  # 模块列表
python3 scripts/sys_tools.py module add --code sales --name 销售管理 \
        --main-class com.jeesite.modules.sales.web.SalesOrderController
python3 scripts/sys_tools.py module delete --code sales
python3 scripts/sys_tools.py menu tree                    # 菜单树（返回的 id 即 menuCode，可作 --parent）
python3 scripts/sys_tools.py menu add --name 销售管理 --module test --sort 9000          # 目录菜单（不写 --href）
python3 scripts/sys_tools.py menu add --name 销售订单 --href /test/aiSalesOrder/list \
        --module test --parent <目录菜单menuCode> --permission test:aiSalesOrder:view --sort 9010
python3 scripts/sys_tools.py menu delete --code <menuCode>
python3 scripts/sys_tools.py dict types                   # 字典类型树
python3 scripts/sys_tools.py dict add-type --type sales_order_status --name 订单状态
python3 scripts/sys_tools.py dict add-data --type sales_order_status --value 1 --label 待付款 --sort 10
python3 scripts/sys_tools.py dict list --type sales_order_status
python3 scripts/sys_tools.py query users --keyword admin
python3 scripts/sys_tools.py query offices --tree
```

要点：

- 模块必填项为 `moduleCode`、`moduleName`、`mainClassName`、`packageName`、`moduleSort`，脚本已给包名与排序默认值。
- 菜单必填 `menuName`、归属模块 `moduleCodes`；不写 `--href` 即建为目录菜单，`menuType` 默认 `1`。`--parent` 缺省 `0`（顶级菜单），业务菜单建议先建模块目录菜单、再挂到其下，父级编码取 `menu tree` 返回的 `id`。
- 字典分两级：`dictType`（类型）与 `dictData`（字典项），字典项排序字段是 `treeSort`。
- `query` 支持 `users`、`employees`、`offices`、`companies`、`roles`、`posts`、`areas`、`modules`、`dict-types`、`menus`；树形数据走 `treeData`，其余走 `listData`。

## 3. 二类：dbm（数据库建模）

> 除 `table list`、`entity list`、`index list`、`join list` 与带 `--dry-run` 的命令外，其余均为写操作，须先确认。

```bash
python3 scripts/dbm_tools.py table create --spec table.json      # 建表（执行 DDL）
python3 scripts/dbm_tools.py table update --spec patch.json      # 加列/改列/删列
python3 scripts/dbm_tools.py table list --keyword sales
python3 scripts/dbm_tools.py table delete --name test_sales_order
python3 scripts/dbm_tools.py index add --table-name test_sales_order --columns order_code --unique
python3 scripts/dbm_tools.py index list --table-name test_sales_order
python3 scripts/dbm_tools.py index delete --table-name test_sales_order --name idx_order_code
python3 scripts/dbm_tools.py entity create --table-name test_sales_order --name SalesOrder
python3 scripts/dbm_tools.py entity update --spec entity_patch.json
python3 scripts/dbm_tools.py entity list --keyword Sales
python3 scripts/dbm_tools.py entity delete --name SalesOrder
python3 scripts/dbm_tools.py join add --spec join.json
python3 scripts/dbm_tools.py join list --entity-name TestData
python3 scripts/dbm_tools.py join remove --entity-name TestData --join-alias b
```

### 3.1 建表规格

```json
{
  "moduleCode": "test", "categoryCode": "default", "dsCode": "default", "status": "8",
  "tables": [{
    "tableName": "test_sales_order", "tableComment": "销售订单",
    "entityName": "TestSalesOrder", "entityLabel": "销售订单",
    "entityType": "Crud", "tplCategory": "crud_main",
    "commonColumns": ["status"],
    "columns": [
      { "label": "订单编号", "name": "order_code", "type": "varchar(64)", "notNull": true },
      { "label": "订单金额", "name": "order_amount", "type": "decimal(19,4)" }
    ]
  }]
}
```

- `status`：`8` 创建（立即执行 DDL，默认）；`9` 只暂存模型，不建物理表。
- 主键 `id varchar(64)` 与 `status` 等审计字段由脚本自动补齐，勿在 `columns` 重复写。
- 列名缺省时用「表名后缀_中文拼音首字母」生成（如 `item_spmc`），生成失败会报错要求显式给 `name`。

### 3.2 修改表规格

```json
{
  "tableName": "test_sales_order",
  "modifyReason": "新增结算方式列",
  "addColumns": [{ "label": "结算方式", "name": "pay_type", "type": "varchar(20)" }],
  "updateColumns": [{ "name": "order_amount", "label": "订单金额", "type": "decimal(19,2)" }],
  "dropColumns": ["old_column"]
}
```

`modifyReason` 是平台强制项，缺了接口会直接拒绝；删列在平台内部用 `status='1'` 标记。

### 3.3 索引

- 索引接口以「表 + 索引列表」整体提交，`indexColumns` 写**列名**（逗号分隔），描述字段是 `indexComments`，类型取 `normal` / `unique`。
- 新增时不传 `--name` 会调用平台 `getIndexName` 生成 `idx_表名_xxxx`。
- 索引维护与改表一样需要修改原因，脚本默认写「新增索引」「删除索引」。

### 3.4 实体与联表

- 建实体时脚本先调 `dbm/entity/form?table.id=…&syncTableToEntity=true`，让平台按表结构生成属性，再只覆盖名称、标签、模块、分类。
- 实体名缺省为「去掉模块前缀的表名转大驼峰」：`test_sales_order` → `SalesOrder`，可用 `--name` 覆盖。
- 维护实体用 `entity update`：`attrs` 按属性名打补丁（`isQuery`、`isSelect`、`queryTypes`、`dictType`、`dataFormat` 等），`entityJoinList`、`whereList`、`orderList` 传全量即整体替换。
- 联表 `join.json` 示例：

```json
{
  "entityName": "TestSalesOrder",
  "joinEntityName": "TestSalesOrderItem",
  "joinType": "LEFT",
  "joinAlias": "b",
  "selectColumns": "b.item_name",
  "joinOnList": [
    { "andOr": "and", "columnName": "a.id", "queryType": "EQ", "columnType": "String", "value": "b.demo_id" }
  ]
}
```

平台会自动补 `joinAttrName`、`joinSort`、被联实体的属性列表；保存后可在 `join list` 中核对。

## 4. 三类：dfm（数据功能与界面）

> 除 `fun list`、`relation list`、`comp show` 外，其余均为写操作，须先确认；`comp add` 还会写入设计器配置，属改动类操作。

```bash
python3 scripts/dfm_tools.py fun create --entity-name SalesOrder --tpl crud_main
python3 scripts/dfm_tools.py fun update --code salesOrder --title 销售订单管理 --permission sales:order:view
python3 scripts/dfm_tools.py fun list --keyword sales
python3 scripts/dfm_tools.py fun delete --code salesOrder
python3 scripts/dfm_tools.py relation list --fun-code salesOrder
python3 scripts/dfm_tools.py relation add --fun-code salesOrder --target-entity SalesOrderItem --fk-attr orderId
python3 scripts/dfm_tools.py relation remove --fun-code salesOrder --target-entity SalesOrderItem
python3 scripts/dfm_tools.py comp add --fun-code salesOrder --template form --file comp.json
python3 scripts/dfm_tools.py comp show --id <组件编号>
python3 scripts/dfm_tools.py comp config --id <组件编号> --file comp.json
```

要点：

- 建功能先调 `dfm/fun/form?entity.id=…` 由平台生成功能编码、名称、标题、权限标识、主键属性，脚本只覆盖显式传入的字段。
- 模板分类 `tplCategory`：`crud_main`（单表/主子表）、`crud_index`（左树右表）、`crud_tree`（树表）；实体为 `Tree` 时缺省 `crud_tree`。
- 主子表关系字段：`relType`（默认 `ONE_TO_MANY`）、`fkAttrName`（子表实体中指向主表的属性名）、`attrName`、`relSort`、`isQuery/isInsert/isUpdate/isDelete`；多对多再给 `targetFkAttrName`。
- 动态界面组件（设计器）：`compConfig` 必须非空，且保存时按平台规则做 **Base64** 编码；组件编号为 UUID，`comp add` 会返回，或从设计器地址栏取得。
- 平台组件列表接口在本实例返回空，因此脚本不提供 `comp list`，请用 `comp show --id` 按编号读取；画布布局建议在设计器里可视化调整，再用 `comp config` 覆盖。

## 5. 编排：一条龙

> `build` 会真实执行 DDL、`delete` 会删表删功能，两者都必须先确认；只有 `schema` 与 `build --dry-run` 可直接执行。

```bash
python3 scripts/auto_build.py schema
python3 scripts/auto_build.py build --spec spec.json --dry-run
python3 scripts/auto_build.py build --spec spec.json
python3 scripts/auto_build.py build --spec spec.json --only table,entity
python3 scripts/auto_build.py delete --spec spec.json
```

`build` 依次执行 dbm 建表 → dbm 建实体 → dfm 建功能；`delete` 按功能 → 实体 → 表（含物理表）顺序回滚。需要细分控制时直接用三个分类脚本。

## 6. 建表规范（写规格时必须遵守）

- 表名 `模块编码_业务名` 的 snake_case，建议 ≤30 字符；列名 snake_case，业务列带业务前缀。
- 主键统一 `id varchar(64)`；审计字段默认挂 `status` 组（`status`、`create_by`、`create_date`、`update_by`、`update_date`、`remarks`）。
- 类型推荐：名称/标题 `varchar(200)`、编码 `varchar(64)`、金额 `decimal(19,4)`、数量 `decimal(10,2)`、标志 `char(1)`、日期 `date`、时间 `datetime`、长文本 `longtext`。
- 树表用 `commonColumns: ["tree","status"]` + `entityType: Tree` + `tplCategory: crud_tree`。
- 主子表先各建一张表与实体，再用 `relation add` 建立关系；本工具不自动建外键约束。
- 索引在表建好后再加，避免首个版本用错列。

## 7. 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| `表名已存在` | 同名表已存在；改结构用 `table update`，要重建先 `table delete` |
| `归属模块不存在` | `moduleCode` 不在模块列表，先 `sys_tools.py module list` 确认或新增模块 |
| `分类不存在` / `数据源不存在` | 用 `dbm_tools.py` 相关接口返回的 `category` / `datasource` 值 |
| `修改原因不能为空` | 改表、改索引必须给 `modifyReason`（脚本有默认值，手工调用接口时注意） |
| `组件配置不能为空` | `comp add`/`comp config` 必须提供 `--file` 或 `--config` |
| `登录信息已过期` | 账号/权限问题，用 `JS_USERNAME`、`JS_PASSWORD` 指定有权限账号 |
| 表状态 `9` | 暂存模式，物理表未建；到「数据表管理」打开该表点「创建」 |
| 建错要回滚 | 用 `auto_build.py delete --spec 同一份规格`，或逐类 `delete` |

## 8. 与其他 Skill 的配合

| 场景 | 配合方式 |
| --- | --- |
| 需求还要落到 Java/Vue 代码 | 先用本工具建好表/实体/功能，再按 `backend-dev`、`frontend-vue`（或 `frontend-beetl`）规范写代码，或在平台生成代码 |
| 先给用户看表结构设计 | 用 `erm-tools` 出 `.erm` 图，确认后把同一设计转成建表规格 |
| 数据权限、字段校验、查询条件 | 用 `dbm_tools.py entity update` 改属性配置，规则见 `backend-dev` 的 `/dbm/` |
| 功能挂菜单 | `sys_tools.py menu add` 指定 `--href` 与 `--permission`，或在平台「数据功能」里创建菜单 |

## 9. 输出与退出码

- 标准输出为 JSON：`{"result": true, "data": ...}` 或 `{"result": false, "message": "..."}`。
- 进度信息在标准错误，便于单独解析结果。
- 退出码：`0` 成功；`2` 参数错误、登录失败、接口校验不通过。
