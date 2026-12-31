#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
二类工具：数据库建模（dbm_tools.py）

覆盖：建表、修改表、索引维护、建实体、维护实体、联表配置，以及数据表/实体的查询与删除。

用法：
    python3 scripts/dbm_tools.py table create --spec table.json
    python3 scripts/dbm_tools.py table update --spec patch.json      # 加列/改列/删列，需 modifyReason
    python3 scripts/dbm_tools.py table list --keyword sales
    python3 scripts/dbm_tools.py table delete --name test_sales_order
    python3 scripts/dbm_tools.py index add --table-name test_sales_order --columns order_code --unique
    python3 scripts/dbm_tools.py index list --table-name test_sales_order
    python3 scripts/dbm_tools.py index delete --table-name test_sales_order --name idx_order_code
    python3 scripts/dbm_tools.py entity create --table-name test_sales_order
    python3 scripts/dbm_tools.py entity update --spec entity_patch.json
    python3 scripts/dbm_tools.py entity list --keyword Sales
    python3 scripts/dbm_tools.py join add --spec join.json
    python3 scripts/dbm_tools.py join list --entity-name TestData

退出码：0 成功；2 参数或接口失败。
"""

import argparse
import json

from sys_tools import (JeeSiteError, STATUS_CREATE, STATUS_NORMAL,
                       add_common_args, log, load_json, ok, parse_column_type,
                       pascal_case, run_command, table_suffix, TYPE_WITHOUT_LENGTH)


def _resolve_module(client, module_code):
    """校验归属模块编码，缺省用 test 或首个模块。"""
    codes = [m.get('moduleCode') for m in client.module_list()]
    if not module_code:
        module_code = 'test' if 'test' in codes else (codes[0] if codes else '')
        log('[WARN] 未指定 moduleCode，改用默认模块：%s' % module_code)
    if module_code not in codes:
        raise JeeSiteError('归属模块不存在：%s。可用模块：%s' % (module_code, '、'.join(codes)))
    return module_code


def _resolve_category(client, category_code):
    """校验业务分类，返回 (编码, 名称)。"""
    category_code = category_code or 'default'
    items = {c.get('id'): c.get('name') for c in client.category_list()}
    if category_code not in items:
        raise JeeSiteError('分类不存在：%s。可用分类：%s' % (category_code, '、'.join(items)))
    return category_code, items[category_code]


def _resolve_datasource(client, ds_code):
    """校验数据源，返回 (编码, 名称)。"""
    ds_code = ds_code or 'default'
    items = {d.get('id'): d.get('name') for d in client.datasource_list()}
    if ds_code not in items:
        raise JeeSiteError('数据源不存在：%s。可用数据源：%s' % (ds_code, '、'.join(items)))
    return ds_code, items[ds_code]


def build_column(client, item, table_name, used, sort):
    """
    按规格里的一条列定义生成平台字段结构。
    参数 item: 列规格 {label,name,type,length,decimal,notNull,pk,default,remarks}；
    参数 table_name: 表名（用于自动列名前缀）；used: 已占用列名集合；sort: 排序号。
    """
    label = str(item.get('label') or item.get('columnComment') or '').strip()
    name = str(item.get('name') or item.get('columnName') or '').strip()
    if not label and not name:
        raise JeeSiteError('列定义缺少 label 或 name：%s' % json.dumps(item, ensure_ascii=False))
    if not name:
        pinyin = client.pinyin(label)
        if not pinyin:
            raise JeeSiteError('列「%s」无法自动生成列名，请补充 name' % label)
        name = table_suffix(table_name) + '_' + pinyin
    if not name[0].isalpha() or not all(c.isalnum() or c == '_' for c in name):
        raise JeeSiteError('列名不合法（需字母开头、字母数字下划线）：%s' % name)
    if name in used:
        raise JeeSiteError('列名重复：%s' % name)
    used.add(name)
    base, real, master = parse_column_type(item.get('type') or 'varchar',
                                           item.get('length'), item.get('decimal'))
    column = {
        'columnName': name,
        'columnComment': label or name,
        'columnType': base,
        'dictColumnType': master,
        'realColumnType': real,
        'isNewRecord': True,
        'isPk': '1' if (item.get('pk') or item.get('primaryKey')) else '0',
        'isNotNull': '1' if (item.get('notNull') or item.get('required')) else '0',
        'isSys': '0',
        'defaultValue': str(item.get('default') if item.get('default') is not None else ''),
        'remarks': str(item.get('remarks') or ''),
        'optionMap': {},
        'id': '',
        'columnSort': sort,
    }
    if base in TYPE_WITHOUT_LENGTH:
        column['columnLength'] = 0
    else:
        start = real.find('(')
        end = real.find(')')
        column['columnLength'] = int(real[start + 1:end].split(',')[0]) if start >= 0 and end > start else 0
    return column


def build_columns(client, table_spec, table_name, id_column):
    """组装完整列清单：主键模板 + 业务列 + 常用字段组，按 10 递增排序。"""
    columns = [dict(id_column)]
    used = {c.get('columnName') for c in columns}
    sort = 20
    for item in table_spec.get('columns') or []:
        columns.append(build_column(client, item, table_name, used, sort))
        sort += 10
    for group in table_spec.get('commonColumns') or ['status']:
        for column in client.common_columns(group):
            if column.get('columnName') in used:
                continue
            used.add(column.get('columnName'))
            column = dict(column)
            column.update({'id': '', 'columnSort': sort})
            columns.append(column)
            sort += 10
    for index, column in enumerate(columns):
        column['columnSort'] = (index + 1) * 10
        column.setdefault('remarks', '')
        column.setdefault('defaultValue', '')
        column.setdefault('optionMap', {})
        column.setdefault('isNotNull', '0')
        column.setdefault('isPk', '0')
        column.setdefault('isSys', '0')
    return columns


def create_table(client, spec, table_spec, dry_run=False):
    """建表并执行 DDL，返回 {id,tableName,tableComment,moduleCode,status}。"""
    module_code = _resolve_module(client, table_spec.get('moduleCode') or spec.get('moduleCode'))
    category_code, category_name = _resolve_category(
        client, table_spec.get('categoryCode') or spec.get('categoryCode'))
    ds_code, ds_name = _resolve_datasource(client, table_spec.get('dsCode') or spec.get('dsCode'))
    table_comment = str(table_spec.get('tableComment') or table_spec.get('label') or '').strip()
    table_name = str(table_spec.get('tableName') or '').strip()
    if not table_name:
        if not table_comment:
            raise JeeSiteError('表规格缺少 tableName 与 tableComment')
        table_name = module_code + '_' + (client.pinyin(table_comment) or pascal_case(table_comment).lower())
    if not table_name[0].isalpha() or not all(c.isalnum() or c == '_' for c in table_name):
        raise JeeSiteError('表名不合法（需字母开头、字母数字下划线）：%s' % table_name)
    if not table_comment:
        raise JeeSiteError('表描述（tableComment）不能为空：%s' % table_name)
    if len(table_name) > 30:
        log('[WARN] 表名超过 30 字符，Oracle 等数据库会截断：%s' % table_name)
    if not dry_run and not client.check_table_name(table_name, ds_code):
        raise JeeSiteError('表名已存在：%s（改结构请用 table update）' % table_name)

    form = client.table_form()
    id_column = next((c for c in (form.get('dbmTable') or {}).get('dbmTableColumnList') or []
                      if c.get('isPk') == '1'), None)
    if not id_column:
        raise JeeSiteError('建表表单未返回主键列模板，请检查 JeeSite 版本')
    payload = {
        'moduleCode': module_code,
        'isSys': str(table_spec.get('isSys') or '0'),
        'dsCode': ds_code, 'dsName': ds_name,
        'categoryCode': category_code, 'categoryName': category_name,
        'tableComment': table_comment, 'tableName': table_name,
        'remarks': str(table_spec.get('remarks') or ''),
        'status': str(table_spec.get('status') or spec.get('status') or STATUS_CREATE),
        'dbmTableColumnList': build_columns(client, table_spec, table_name, id_column),
        'dbmTableIndexList': [],
    }
    if dry_run:
        log('[DRY-RUN] 建表负载：' + json.dumps(payload, ensure_ascii=False))
        return {'tableName': table_name, 'tableComment': table_comment, 'status': payload['status']}
    result = client.save_table(payload, is_new=True)
    table_id = result.get('id')
    if not table_id:
        raise JeeSiteError('建表接口未返回主键：%s' % result.get('message'))
    saved = client.table_form(table_id).get('dbmTable') or {}
    log('[ OK ] 数据表已创建：%s（id=%s，status=%s）' % (table_name, table_id, saved.get('status')))
    return {'id': table_id, 'tableName': table_name, 'tableComment': table_comment,
            'moduleCode': module_code, 'status': saved.get('status')}


def update_table(client, spec, dry_run=False):
    """
    修改已有表：加列、改列、删列，保存时执行增量 DDL。
    参数 spec: {tableName, modifyReason, addColumns[], updateColumns[], dropColumns[]}
    """
    table_name = spec.get('tableName')
    if not table_name:
        raise JeeSiteError('修改表需要 tableName')
    reason = spec.get('modifyReason')
    if not reason:
        raise JeeSiteError('修改表需要 modifyReason（修改原因，平台强制要求）')
    row = client.find_table(table_name)
    if not row:
        raise JeeSiteError('数据表不存在：%s' % table_name)
    table = client.table_form(row['id']).get('dbmTable') or {}
    columns = table.get('dbmTableColumnList') or []
    used = {c.get('columnName') for c in columns if c.get('status') != '1'}

    # 改列：按列名定位后覆盖传入的属性
    for patch in spec.get('updateColumns') or []:
        target = next((c for c in columns if c.get('columnName') == patch.get('name')), None)
        if not target:
            raise JeeSiteError('要修改的列不存在：%s' % patch.get('name'))
        if patch.get('label'):
            target['columnComment'] = patch['label']
        if patch.get('type') or patch.get('length') or patch.get('decimal'):
            base, real, master = parse_column_type(patch.get('type') or target.get('columnType'),
                                                   patch.get('length'), patch.get('decimal'))
            target.update({'columnType': base, 'dictColumnType': master, 'realColumnType': real})
        if 'notNull' in patch:
            target['isNotNull'] = '1' if patch['notNull'] else '0'
        if 'default' in patch:
            target['defaultValue'] = '' if patch['default'] is None else str(patch['default'])
        if patch.get('remarks') is not None:
            target['remarks'] = str(patch['remarks'])
    # 删列：平台用 status=1 标记删除
    for name in spec.get('dropColumns') or []:
        target = next((c for c in columns if c.get('columnName') == name), None)
        if not target:
            raise JeeSiteError('要删除的列不存在：%s' % name)
        target['status'] = '1'
        used.discard(name)
    # 加列：排序号接在现有列之后
    sort = (max([int(c.get('columnSort') or 0) for c in columns] or [0]) // 10 + 1) * 10
    for item in spec.get('addColumns') or []:
        columns.append(build_column(client, item, table_name, used, sort))
        sort += 10

    table['dbmTableColumnList'] = columns
    table['status'] = STATUS_NORMAL
    table.setdefault('dataMap', {})['modifyReason'] = reason
    if dry_run:
        log('[DRY-RUN] 改表负载：' + json.dumps(table, ensure_ascii=False)[:2000])
        return {'tableName': table_name, 'dryRun': True}
    client.save_table(table, is_new=False, table_id=row['id'])
    log('[ OK ] 数据表已修改：%s' % table_name)
    return {'tableName': table_name, 'id': row['id'], 'modifyReason': reason}


def cmd_table(args, client):
    """数据表：create / update / list / delete。"""
    if args.action == 'create':
        spec = load_json(args.spec)
        tables = spec.get('tables') or [spec]
        return ok([create_table(client, spec, t, args.dry_run) for t in tables])
    if args.action == 'update':
        return ok(update_table(client, load_json(args.spec), args.dry_run))
    if args.action == 'list':
        rows = client.list_tables(args.keyword)
        return ok([{k: r.get(k) for k in ('id', 'tableName', 'tableComment', 'moduleCode',
                                         'dsCode', 'status')} for r in rows])
    if args.action == 'delete':
        if not args.name:
            raise JeeSiteError('删除数据表需要 --name')
        row = client.find_table(args.name)
        if not row:
            raise JeeSiteError('数据表不存在：%s' % args.name)
        return ok(client.delete_table(row['id'], sync_to_db=not args.keep_db))
    raise JeeSiteError('未知表操作：%s' % args.action)


def cmd_index(args, client):
    """索引：list / add / delete（走「索引维护」接口，索引字段写列名）。"""
    if not args.table_name:
        raise JeeSiteError('索引操作需要 --table-name')
    row = client.find_table(args.table_name)
    if not row:
        raise JeeSiteError('数据表不存在：%s' % args.table_name)
    table = client.table_index_form(row['id']).get('dbmTable') or {}
    indexes = table.get('dbmTableIndexList') or []

    if args.action == 'list':
        return ok([{'id': item.get('id'), 'indexName': item.get('indexName'),
                    'indexType': item.get('indexType'),
                    'indexColumns': item.get('indexColumns'),
                    'indexComments': item.get('indexComments')} for item in indexes])

    reason = args.reason or ('新增索引' if args.action == 'add' else '删除索引')
    if args.action == 'add':
        if not args.columns:
            raise JeeSiteError('新增索引需要 --columns，逗号分隔的列名')
        known = {c.get('columnName') for c in
                 (client.table_form(row['id']).get('dbmTable') or {}).get('dbmTableColumnList') or []}
        for name in [x.strip() for x in args.columns.split(',') if x.strip()]:
            if known and name not in known:
                raise JeeSiteError('索引列不存在：%s' % name)
        index_name = args.name or client.index_name(args.table_name)
        indexes.append({
            'id': '', 'isNewRecord': True,
            'indexName': index_name,
            'indexColumns': args.columns,
            'indexComments': args.description or '',
            'indexType': 'unique' if args.unique else 'normal',
        })
        log('[ OK ] 准备新增索引：%s(%s)' % (index_name, args.columns))
    else:
        target = next((i for i in indexes
                       if i.get('indexName') == args.name or i.get('id') == args.name), None)
        if not target:
            raise JeeSiteError('索引不存在：%s' % args.name)
        target['status'] = '1'
        log('[ OK ] 准备删除索引：%s' % args.name)

    table['dbmTableIndexList'] = indexes
    table['status'] = STATUS_NORMAL
    table.setdefault('dataMap', {})['modifyReason'] = reason
    if args.dry_run:
        log('[DRY-RUN] 索引负载：' + json.dumps(indexes, ensure_ascii=False)[:1500])
        return ok({'tableName': args.table_name, 'dryRun': True})
    client.save_table_index(table, is_new=False, index_id=row['id'])
    return ok({'tableName': args.table_name, 'action': args.action, 'modifyReason': reason})


def create_entity(client, spec, table_spec, table_info, dry_run=False):
    """按数据表创建实体（属性由平台按列自动同步生成）。"""
    table_alias = str(table_spec.get('tableAlias') or 'a')
    table_id = table_info.get('id')
    if not table_id:
        raise JeeSiteError('创建实体缺少数据表主键，请先建表')
    entity = (client.entity_form(table_id, table_alias).get('dbmEntity') or {})
    if not entity:
        raise JeeSiteError('实体表单未返回默认数据：%s' % table_info.get('tableName'))
    entity_name = str(table_spec.get('entityName') or '').strip()
    if not entity_name:
        # 缺省用去掉模块前缀后的表名转大驼峰：test_sales_order -> SalesOrder
        base_name = table_info['tableName']
        prefix = str(table_info.get('moduleCode') or '') + '_'
        if prefix and base_name.startswith(prefix):
            base_name = base_name[len(prefix):]
        entity_name = pascal_case(base_name)
    if not entity_name[:1].isupper():
        raise JeeSiteError('实体名称需大写字母开头：%s' % entity_name)
    category_code, category_name = _resolve_category(
        client, table_spec.get('categoryCode') or spec.get('categoryCode'))
    module_code = _resolve_module(client, table_spec.get('moduleCode')
                                  or table_info.get('moduleCode') or spec.get('moduleCode'))
    if not dry_run and not client.check_entity_name(entity_name):
        raise JeeSiteError('实体名称已存在：%s' % entity_name)
    entity.update({
        'entityName': entity_name,
        'entityLabel': str(table_spec.get('entityLabel') or table_info.get('tableComment')),
        'entityType': str(table_spec.get('entityType') or entity.get('entityType') or 'Crud'),
        'moduleCode': module_code,
        'categoryCode': category_code, 'categoryName': category_name,
        'tableAlias': table_alias,
        'isSys': str(table_spec.get('isSys') or '0'),
        'remarks': str(table_spec.get('remarks') or ''),
    })
    entity.setdefault('table', {})
    entity['table']['id'] = table_id
    entity['table']['dsCode'] = entity['table'].get('dsCode') or 'default'
    if dry_run:
        log('[DRY-RUN] 实体负载：' + json.dumps(entity, ensure_ascii=False)[:2000])
        return {'entityName': entity_name, 'entityLabel': entity.get('entityLabel'),
                'entityType': entity.get('entityType')}
    client.save_entity(entity, is_new=True)
    saved = client.find_entity(entity_name)
    if not saved:
        raise JeeSiteError('实体保存后未查询到：%s' % entity_name)
    log('[ OK ] 数据实体已创建：%s（id=%s）' % (entity_name, saved.get('id')))
    return {'id': saved.get('id'), 'entityName': entity_name,
            'entityLabel': entity.get('entityLabel'), 'entityType': saved.get('entityType'),
            'moduleCode': module_code}


def update_entity(client, spec, dry_run=False):
    """
    维护已有实体：改基础信息、按属性名批量改属性配置，或整体替换联表/条件/排序。
    参数 spec: {entityName, entityLabel?, attrs:[{attrName,...}], entityJoinList?, whereList?, orderList?}
    """
    entity_name = spec.get('entityName')
    if not entity_name:
        raise JeeSiteError('维护实体需要 entityName')
    row = client.find_entity(entity_name)
    if not row:
        raise JeeSiteError('实体不存在：%s' % entity_name)
    entity = client.get('/dbm/entity/form', {'id': row['id']}).get('dbmEntity') or {}
    for key in ('entityLabel', 'entityType', 'moduleCode', 'tableAlias', 'remarks',
                'viewCode', 'viewName', 'isSys'):
        if key in spec:
            entity[key] = spec[key]
    if spec.get('categoryCode'):
        entity['categoryCode'], entity['categoryName'] = _resolve_category(client, spec['categoryCode'])
    # 按属性名打补丁：可改查询/选择/插入/更新、字典、校验、格式化等
    for patch in spec.get('attrs') or []:
        target = next((a for a in entity.get('entityAttrList') or []
                       if a.get('attrName') == patch.get('attrName')), None)
        if not target:
            raise JeeSiteError('实体属性不存在：%s' % patch.get('attrName'))
        target.update({k: v for k, v in patch.items() if k != 'attrName'})
    for key in ('entityJoinList', 'whereList', 'orderList'):
        if key in spec:
            entity[key] = spec[key]
    if dry_run:
        log('[DRY-RUN] 实体维护负载：' + json.dumps(entity, ensure_ascii=False)[:2000])
        return {'entityName': entity_name, 'dryRun': True}
    client.save_entity(entity, is_new=False, entity_id=row['id'])
    log('[ OK ] 数据实体已更新：%s' % entity_name)
    return {'id': row['id'], 'entityName': entity_name}


def cmd_entity(args, client):
    """实体：create / update / list / delete。"""
    if args.action == 'create':
        spec = load_json(args.spec) if args.spec else {}
        table_name = args.table_name or spec.get('tableName')
        if not table_name:
            raise JeeSiteError('创建实体需要 --table-name 或规格里的 tableName')
        table_row = client.find_table(table_name)
        if not table_row:
            raise JeeSiteError('数据表不存在：%s' % table_name)
        table_spec = dict(spec.get('tables', [{}])[0]) if spec.get('tables') else dict(spec)
        table_spec.setdefault('tableName', table_name)
        if args.name:
            table_spec['entityName'] = args.name
        table_info = {'id': table_row.get('id'), 'tableName': table_name,
                      'tableComment': table_row.get('tableComment'),
                      'moduleCode': table_row.get('moduleCode')}
        return ok(create_entity(client, spec, table_spec, table_info, False))
    if args.action == 'update':
        return ok(update_entity(client, load_json(args.spec), args.dry_run))
    if args.action == 'list':
        rows = client.list_entities(args.keyword)
        return ok([{k: r.get(k) for k in ('id', 'entityName', 'entityLabel', 'entityType',
                                         'moduleCode', 'status')} for r in rows])
    if args.action == 'delete':
        if not args.name:
            raise JeeSiteError('删除实体需要 --name')
        row = client.find_entity(args.name)
        if not row:
            raise JeeSiteError('实体不存在：%s' % args.name)
        return ok(client.delete_entity(row['id']))
    raise JeeSiteError('未知实体操作：%s' % args.action)


def cmd_join(args, client):
    """联表配置：list 查询 / add 追加 / remove 删除。"""
    entity_name = args.entity_name or (load_json(args.spec).get('entityName') if args.spec else None)
    if not entity_name:
        raise JeeSiteError('联表操作需要 --entity-name')
    row = client.find_entity(entity_name)
    if not row:
        raise JeeSiteError('实体不存在：%s' % entity_name)
    entity = client.get('/dbm/entity/form', {'id': row['id']}).get('dbmEntity') or {}
    joins = entity.get('entityJoinList') or []

    if args.action == 'list':
        return ok([{'joinAlias': j.get('joinAlias'), 'joinType': j.get('joinType'),
                    'joinEntity': (j.get('joinEntity') or {}).get('entityName'),
                    'joinOnList': j.get('joinOnList'),
                    'selectColumns': j.get('selectColumns')} for j in joins])

    spec = load_json(args.spec) if args.spec else {}
    if args.action == 'add':
        if not spec.get('joinEntityName'):
            raise JeeSiteError('联表需要 joinEntityName（被联实体名）')
        join_row = client.find_entity(spec['joinEntityName'])
        if not join_row:
            raise JeeSiteError('被联实体不存在：%s' % spec['joinEntityName'])
        base = (client.entity_join_form(row['id'], join_row['id']).get('dbmEntityJoin') or {})
        base.update({
            'joinType': spec.get('joinType') or 'LEFT',
            'isLazy': str(spec.get('isLazy') or '0'),
            'joinAlias': spec.get('joinAlias') or (chr(ord('a') + len(joins) + 1)),
            'joinSort': (max([int(j.get('joinSort') or 0) for j in joins] or [0]) + 10),
            'joinOnList': spec.get('joinOnList') or [],
            'selectColumns': spec.get('selectColumns') or '',
            'remarks': spec.get('remarks') or '',
        })
        base.setdefault('joinEntity', {})
        base['joinEntity']['id'] = join_row['id']
        joins.append(base)
        log('[ OK ] 准备新增联表：%s -> %s' % (entity_name, spec['joinEntityName']))
    else:
        alias = spec.get('joinAlias') or args.join_alias
        target = next((j for j in joins if j.get('joinAlias') == alias), None)
        if not target:
            raise JeeSiteError('联表不存在：%s' % alias)
        target['status'] = '1'
        log('[ OK ] 准备删除联表：%s' % alias)

    entity['entityJoinList'] = joins
    if args.dry_run:
        log('[DRY-RUN] 联表负载：' + json.dumps(joins, ensure_ascii=False)[:1500])
        return ok({'entityName': entity_name, 'dryRun': True})
    client.save_entity(entity, is_new=False, entity_id=row['id'])
    return ok({'entityName': entity_name, 'action': args.action, 'joins': len(joins)})


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(description='JeeSite 数据库建模工具（二类）')
    add_common_args(parser)
    groups = parser.add_subparsers(dest='group', required=True)

    table = groups.add_parser('table', help='数据表：create / update / list / delete')
    table.add_argument('action', choices=['create', 'update', 'list', 'delete'])
    table.add_argument('--spec', help='规格 JSON 文件，- 表示标准输入')
    table.add_argument('--keyword', help='列表查询关键字')
    table.add_argument('--name', help='表名（删除时用）')
    table.add_argument('--keep-db', action='store_true', help='删除时保留物理表')
    table.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    table.set_defaults(handler=cmd_table)

    index = groups.add_parser('index', help='索引：list / add / delete')
    index.add_argument('action', choices=['list', 'add', 'delete'])
    index.add_argument('--table-name', dest='table_name', required=True, help='表名')
    index.add_argument('--columns', help='索引列，逗号分隔的列名')
    index.add_argument('--name', help='索引名称（新增时缺省自动生成；删除时指定名称或 id）')
    index.add_argument('--unique', action='store_true', help='唯一索引')
    index.add_argument('--reason', help='修改原因')
    index.add_argument('--description', help='备注')
    index.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    index.set_defaults(handler=cmd_index)

    entity = groups.add_parser('entity', help='实体：create / update / list / delete')
    entity.add_argument('action', choices=['create', 'update', 'list', 'delete'])
    entity.add_argument('--spec', help='规格 JSON 文件')
    entity.add_argument('--table-name', dest='table_name', help='创建实体时关联的表名')
    entity.add_argument('--keyword', help='列表查询关键字')
    entity.add_argument('--name', help='实体名（删除时用）')
    entity.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    entity.set_defaults(handler=cmd_entity)

    join = groups.add_parser('join', help='联表配置：list / add / remove')
    join.add_argument('action', choices=['list', 'add', 'remove'])
    join.add_argument('--spec', help='联表规格 JSON（含 entityName、joinEntityName、joinOnList 等）')
    join.add_argument('--entity-name', dest='entity_name', help='主实体名')
    join.add_argument('--join-alias', dest='join_alias', help='联表别名（删除时用）')
    join.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    join.set_defaults(handler=cmd_join)
    return parser


def main(argv=None):
    """命令行入口。"""
    args = build_parser().parse_args(argv)
    return run_command(args.handler, args)


if __name__ == '__main__':
    raise SystemExit(main())
