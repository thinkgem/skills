#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一条龙编排：建表 + 建实体 + 建功能（auto_build.py）

用途：
    面向「帮我创建一个销售系统相关表」这类需求，一次调用串起
    dbm_tools（建表/建实体）与 dfm_tools（建功能），并支持按同一份规格回滚。
    细分操作请直接用 sys_tools.py / dbm_tools.py / dfm_tools.py。

用法：
    python3 scripts/auto_build.py schema                 # 打印规格模板
    python3 scripts/auto_build.py build --spec spec.json # 建表 + 实体 + 功能
    python3 scripts/auto_build.py build --spec spec.json --dry-run
    python3 scripts/auto_build.py build --spec spec.json --only table,entity
    python3 scripts/auto_build.py delete --spec spec.json

退出码：0 成功；2 参数或接口失败。
"""

import argparse
import json

from sys_tools import (JeeSiteError, STATUS_CREATE, add_common_args, log,
                       load_json, ok, run_command)
from dbm_tools import create_entity, create_table
from dfm_tools import create_fun


def schema_template():
    """返回规格模板（可直接照抄修改）。"""
    return {
        'moduleCode': 'test',
        'categoryCode': 'default',
        'dsCode': 'default',
        'status': STATUS_CREATE,
        'tables': [{
            'tableName': 'test_sales_order',
            'tableComment': '销售订单',
            'entityName': 'TestSalesOrder',
            'entityLabel': '销售订单',
            'entityType': 'Crud',
            'tplCategory': 'crud_main',
            'tableAlias': 'a',
            'commonColumns': ['status'],
            'columns': [
                {'label': '订单编号', 'name': 'order_code', 'type': 'varchar(64)', 'notNull': True},
                {'label': '客户名称', 'name': 'cust_name', 'type': 'varchar(200)'},
                {'label': '订单金额', 'name': 'order_amount', 'type': 'decimal(19,4)'},
            ],
        }],
    }


def build(client, spec, only=None, dry_run=False):
    """
    按规格批量执行：建表 → 建实体 → 建功能。
    参数 spec: 完整规格；only: 限定步骤集合；dry_run: 不写库。
    """
    tables = spec.get('tables') or []
    if not tables:
        raise JeeSiteError('规格里没有 tables，无法执行')
    steps = set(only or ('table', 'entity', 'fun'))
    results = []
    for table_spec in tables:
        log('== 处理表：%s' % (table_spec.get('tableName') or table_spec.get('tableComment')))
        item = {'table': create_table(client, spec, table_spec, dry_run)}
        if 'entity' in steps or 'fun' in steps:
            if table_spec.get('skipEntity'):
                item['entity'] = {'skipped': True}
            elif not item['table'].get('id'):
                item['entity'] = {'dryRun': True}
            else:
                item['entity'] = create_entity(client, spec, table_spec, item['table'], dry_run)
            if 'fun' in steps and not table_spec.get('skipFun') and not item['entity'].get('dryRun'):
                item['fun'] = create_fun(client, spec, table_spec, item['entity'], dry_run)
        results.append(item)
    return results


def delete_by_spec(client, spec):
    """按规格清理：功能 → 实体 → 数据表（含物理表）。"""
    from sys_tools import pascal_case, table_suffix
    results = []
    for table_spec in reversed(spec.get('tables') or []):
        table_name = table_spec.get('tableName')
        item = {'tableName': table_name}
        table_row = client.find_table(table_name) if table_name else None
        entity_name = str(table_spec.get('entityName')
                          or pascal_case(table_suffix(table_name or '')))
        entity_row = client.find_entity(entity_name)
        if entity_row:
            item['entity'] = entity_name
            for fun in client.list_funs(None, 200):
                if (fun.get('entity') or {}).get('id') == entity_row.get('id'):
                    client.delete_fun(fun.get('id'))
                    item.setdefault('funs', []).append(fun.get('funCode'))
            client.delete_entity(entity_row.get('id'))
        if table_row:
            client.delete_table(table_row.get('id'), sync_to_db=True)
            item['table'] = table_name
        log('[ OK ] 已清理：%s' % table_name)
        results.append(item)
    return results


def cmd_schema(args, client):
    """输出规格模板。"""
    return schema_template()


def cmd_build(args, client):
    """执行一条龙建表。"""
    spec = load_json(args.spec)
    if args.status:
        spec['status'] = args.status
    only = [s.strip() for s in args.only.split(',')] if args.only else None
    return ok(build(client, spec, only, args.dry_run),
              dryRun=args.dry_run)


def cmd_delete(args, client):
    """按规格回滚清理。"""
    return ok(delete_by_spec(client, load_json(args.spec)))


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(description='JeeSite 建表 + 实体 + 功能一条龙')
    add_common_args(parser)
    groups = parser.add_subparsers(dest='command', required=True)
    groups.add_parser('schema', help='打印规格模板').set_defaults(handler=cmd_schema)

    builder = groups.add_parser('build', help='按规格建表 + 建实体 + 建功能')
    builder.add_argument('--spec', required=True, help='规格 JSON 文件，- 表示标准输入')
    builder.add_argument('--only', help='只执行部分步骤：table,entity,fun')
    builder.add_argument('--status', help='覆盖建表状态：8 创建（默认）、9 暂存')
    builder.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    builder.set_defaults(handler=cmd_build)

    deleter = groups.add_parser('delete', help='按规格清理功能、实体与数据表')
    deleter.add_argument('--spec', required=True, help='规格 JSON 文件')
    deleter.set_defaults(handler=cmd_delete)
    return parser


def main(argv=None):
    """命令行入口。"""
    args = build_parser().parse_args(argv)
    return run_command(args.handler, args)


if __name__ == '__main__':
    raise SystemExit(main())
