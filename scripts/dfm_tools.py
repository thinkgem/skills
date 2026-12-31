#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三类工具：数据功能与动态界面（dfm_tools.py）

覆盖：建立功能、修改/维护功能、功能关联实体（主子表关系）、动态界面配置（功能组件）。

用法：
    python3 scripts/dfm_tools.py fun create --entity-name SalesOrder
    python3 scripts/dfm_tools.py fun create --entity-name SalesOrder --tpl crud_main --dry-run
    python3 scripts/dfm_tools.py fun update --code salesOrder --title 销售订单管理 --permission sales:order:view
    python3 scripts/dfm_tools.py fun list --keyword sales
    python3 scripts/dfm_tools.py fun delete --code salesOrder
    python3 scripts/dfm_tools.py relation list --fun-code salesOrder
    python3 scripts/dfm_tools.py relation add --fun-code salesOrder --target-entity SalesOrderItem --fk-attr salesOrderId
    python3 scripts/dfm_tools.py comp list --fun-code salesOrder
    python3 scripts/dfm_tools.py comp add --fun-code salesOrder --template list
    python3 scripts/dfm_tools.py comp reset --fun-code salesOrder --comp-code list

退出码：0 成功；2 参数或接口失败。
"""

import argparse
import base64
import json
import uuid

from sys_tools import (JeeSiteError, add_common_args, camel_case, log,
                       load_json, ok, run_command)


def encode_comp_config(config):
    """
    把设计器 JSON 编码成平台要求的形式（前端 encryptByBase64：UTF-8 转 Base64）。
    参数 config: dict 或 JSON 字符串；返回 Base64 字符串。
    """
    if not config:
        return ''
    text = config if isinstance(config, str) else json.dumps(config, ensure_ascii=False)
    return base64.b64encode(text.encode('utf-8')).decode('ascii')


def decode_comp_config(config):
    """把已保存的 compConfig 还原成 JSON 文本；不是 Base64 时原样返回。"""
    if not config:
        return ''
    try:
        return base64.b64decode(config.encode('ascii')).decode('utf-8')
    except (ValueError, UnicodeDecodeError):
        return config


def _resolve_category(client, category_code):
    """校验业务分类，返回 (编码, 名称)。"""
    category_code = category_code or 'default'
    items = {c.get('id'): c.get('name') for c in client.category_list()}
    if category_code not in items:
        raise JeeSiteError('分类不存在：%s。可用分类：%s' % (category_code, '、'.join(items)))
    return category_code, items[category_code]


def _fun_form_by_id(client, fun_id):
    """按主键读取功能表单（编辑态）。"""
    form = client.get('/dfm/fun/form', {'id': fun_id})
    fun = form.get('dfmFun') or {}
    if not fun:
        raise JeeSiteError('功能表单未返回数据：%s' % fun_id)
    return form, fun


def create_fun(client, spec, table_spec, entity_info, dry_run=False):
    """
    按实体创建功能。
    参数 entity_info: {id, entityName, entityLabel, entityType}
    返回 {id, funCode, funName, funTitle, tplCategory}
    """
    entity_id = entity_info.get('id')
    if not entity_id:
        raise JeeSiteError('创建功能缺少实体主键')
    form = client.fun_form(entity_id)
    fun = form.get('dfmFun') or {}
    if not fun:
        raise JeeSiteError('功能表单未返回默认数据：%s' % entity_info.get('entityName'))
    tpl_values = [item.get('value') for item in (form.get('tplCategoryList') or [])]
    entity_type = str(table_spec.get('entityType') or entity_info.get('entityType') or '')
    default_tpl = 'crud_tree' if 'Tree' in entity_type else 'crud_main'
    tpl_category = str(table_spec.get('tplCategory') or default_tpl)
    if tpl_values and tpl_category not in tpl_values:
        raise JeeSiteError('模板分类不存在：%s。可用：%s' % (tpl_category, '、'.join(tpl_values)))
    fun_code = str(table_spec.get('funCode') or fun.get('funCode')
                   or camel_case(entity_info['entityName']))
    if not fun_code[:1].islower():
        raise JeeSiteError('功能编码需小写字母开头：%s' % fun_code)
    if not dry_run and not client.check_fun_code(fun_code):
        raise JeeSiteError('功能编码已存在：%s' % fun_code)
    category_code, category_name = _resolve_category(
        client, table_spec.get('categoryCode') or spec.get('categoryCode'))
    fun.update({
        'funCode': fun_code,
        'funName': str(table_spec.get('funName') or fun.get('funName')
                       or entity_info.get('entityLabel') or ''),
        'funTitle': str(table_spec.get('funTitle') or fun.get('funTitle')
                        or (str(entity_info.get('entityLabel') or '') + '管理')),
        'permission': str(table_spec.get('permission') or fun.get('permission') or ''),
        'tplCategory': tpl_category,
        'categoryCode': category_code, 'categoryName': category_name,
        'remarks': str(table_spec.get('remarks') or ''),
    })
    fun.setdefault('entity', {})
    fun['entity']['id'] = entity_id
    if dry_run:
        log('[DRY-RUN] 功能负载：' + json.dumps(
            {k: fun.get(k) for k in ('funCode', 'funName', 'funTitle', 'permission',
                                     'tplCategory', 'categoryCode')}, ensure_ascii=False))
        return {'funCode': fun_code, 'tplCategory': tpl_category, 'dryRun': True}
    client.save_fun(fun, is_new=True)
    saved = client.find_fun(fun_code)
    if not saved:
        raise JeeSiteError('功能保存后未查询到：%s' % fun_code)
    log('[ OK ] 数据功能已创建：%s（id=%s，模板=%s）' % (fun_code, saved.get('id'), tpl_category))
    return {'id': saved.get('id'), 'funCode': fun_code,
            'funName': fun.get('funName'), 'funTitle': fun.get('funTitle'),
            'tplCategory': tpl_category}


def cmd_fun(args, client):
    """功能：create / update / list / delete。"""
    if args.action == 'list':
        rows = client.list_funs(args.keyword)
        return ok([{k: r.get(k) for k in ('id', 'funCode', 'funName', 'funTitle',
                                         'permission', 'tplCategory', 'status')} for r in rows])
    if args.action == 'create':
        if not args.entity_name:
            raise JeeSiteError('创建功能需要 --entity-name')
        entity_row = client.find_entity(args.entity_name)
        if not entity_row:
            raise JeeSiteError('实体不存在：%s' % args.entity_name)
        table_spec = {'tplCategory': args.tpl, 'funCode': args.code,
                      'funName': args.name, 'funTitle': args.title,
                      'permission': args.permission, 'categoryCode': args.category,
                      'entityType': entity_row.get('entityType')}
        entity_info = {'id': entity_row.get('id'), 'entityName': entity_row.get('entityName'),
                       'entityLabel': entity_row.get('entityLabel'),
                       'entityType': entity_row.get('entityType')}
        return ok(create_fun(client, {}, table_spec, entity_info, args.dry_run))
    row = client.find_fun(args.code) if args.code else None
    if not row:
        raise JeeSiteError('功能不存在：%s' % args.code)
    if args.action == 'delete':
        return ok(client.delete_fun(row['id']))
    # update：按需覆盖名称、标题、权限、模板分类、关联实体等
    form, fun = _fun_form_by_id(client, row['id'])
    for key, value in (('funName', args.name), ('funTitle', args.title),
                       ('permission', args.permission), ('tplCategory', args.tpl),
                       ('remarks', args.remarks)):
        if value:
            fun[key] = value
    if args.category:
        fun['categoryCode'], fun['categoryName'] = _resolve_category(client, args.category)
    if args.dry_run:
        log('[DRY-RUN] 功能维护负载：' + json.dumps(
            {k: fun.get(k) for k in ('funCode', 'funName', 'funTitle', 'permission',
                                     'tplCategory', 'categoryCode')}, ensure_ascii=False))
        return ok({'funCode': args.code, 'dryRun': True})
    client.save_fun(fun, is_new=False, fun_id=row['id'])
    log('[ OK ] 数据功能已更新：%s' % args.code)
    return ok({'id': row['id'], 'funCode': args.code})


def cmd_relation(args, client):
    """功能关联实体（主子表关系）：list / add / remove。"""
    if not args.fun_code:
        raise JeeSiteError('关联实体操作需要 --fun-code')
    fun_row = client.find_fun(args.fun_code)
    if not fun_row:
        raise JeeSiteError('功能不存在：%s' % args.fun_code)
    form, fun = _fun_form_by_id(client, fun_row['id'])
    relations = fun.get('funRelationList') or []

    if args.action == 'list':
        return ok([{'id': r.get('id'), 'relType': r.get('relType'),
                    'targetEntity': (r.get('targetEntity') or {}).get('entityName'),
                    'entity': (r.get('entity') or {}).get('entityName'),
                    'fkAttrName': r.get('fkAttrName'),
                    'targetFkAttrName': r.get('targetFkAttrName'),
                    'relSort': r.get('relSort')} for r in relations])

    if args.action == 'add':
        if not args.target_entity:
            raise JeeSiteError('新增关联需要 --target-entity（子表实体名）')
        target = client.find_entity(args.target_entity)
        if not target:
            raise JeeSiteError('目标实体不存在：%s' % args.target_entity)
        if not args.fk_attr:
            raise JeeSiteError('新增关联需要 --fk-attr（子表实体中指向主表的外键属性名）')
        # 关联记录字段与平台主子表配置一致：relType 默认 ONE_TO_MANY
        relation = {
            'isNewRecord': True,
            'optionMap': {},
            'attrName': camel_case(args.target_entity),
            'relType': args.rel_type or 'ONE_TO_MANY',
            'fkAttrName': args.fk_attr,
            'targetFkAttrName': args.target_fk_attr or '',
            'isQuery': '1', 'isInsert': '1', 'isUpdate': '1', 'isDelete': '1',
            'relSort': (max([int(r.get('relSort') or 0) for r in relations] or [0]) + 10),
            'entity': {'id': target['id']},
        }
        relations.append(relation)
        log('[ OK ] 准备新增关联实体：%s -> %s' % (args.fun_code, args.target_entity))
    else:
        target_row = next((r for r in relations
                           if r.get('id') == args.id
                           or (r.get('targetEntity') or {}).get('entityName') == args.target_entity), None)
        if not target_row:
            raise JeeSiteError('关联实体不存在：%s' % (args.id or args.target_entity))
        target_row['status'] = '1'
        log('[ OK ] 准备删除关联实体：%s' % args.target_entity)

    fun['funRelationList'] = relations
    if args.dry_run:
        log('[DRY-RUN] 关联实体负载：' + json.dumps(relations, ensure_ascii=False)[:1500])
        return ok({'funCode': args.fun_code, 'dryRun': True})
    client.save_fun(fun, is_new=False, fun_id=fun_row['id'])
    return ok({'funCode': args.fun_code, 'action': args.action, 'relations': len(relations)})


def cmd_comp(args, client):
    """
    动态界面配置（功能组件）：add 新建 / show 查看 / config 覆盖配置。
    组件编号（id）由脚本新建或从设计器地址栏取得；平台组件列表接口在本实例返回空，故不提供 list。
    """
    if args.action == 'add':
        if not args.fun_code:
            raise JeeSiteError('新建组件需要 --fun-code')
        fun_row = client.find_fun(args.fun_code)
        if not fun_row:
            raise JeeSiteError('功能不存在：%s' % args.fun_code)
        if not (args.config or args.file):
            raise JeeSiteError('新建组件需要 --file 或 --config（设计器 JSON，平台要求组件配置不能为空）')
        form = client.fun_comp_form(fun_row['id'])
        comp = dict(form.get('dfmFunComp') or {})
        templates = {t.get('value'): t for t in form.get('compTemplateList') or []}
        template = args.template or 'list'
        if template not in templates:
            raise JeeSiteError('组件模版不存在：%s。可用：%s' % (template, '、'.join(templates)))
        comp_id = str(uuid.uuid4())
        comp.update({
            'id': comp_id,
            'fun': {'id': fun_row['id']},
            'compCode': args.code or (args.fun_code + template),
            'compName': args.name or templates[template].get('compName') or template,
            'compTemplate': template,
            'compSort': (max([int(c.get('compSort') or 0) for c in
                              client.list_fun_comps(fun_row['id'])] or [0]) + 10),
            'compConfig': encode_comp_config(load_json(args.file) if args.file else args.config),
            'optionMap': {},
        })
        if args.dry_run:
            log('[DRY-RUN] 组件负载：' + json.dumps(
                {k: comp.get(k) for k in ('id', 'compCode', 'compName', 'compTemplate',
                                          'compSort')}, ensure_ascii=False))
            return ok({'id': comp_id, 'dryRun': True})
        client.save_fun_comp(comp, is_new=True, comp_id=comp_id)
        log('[ OK ] 界面组件已创建：%s（id=%s）' % (comp['compCode'], comp_id))
        return ok({'id': comp_id, 'compCode': comp['compCode'], 'template': template})

    if not args.id:
        raise JeeSiteError('组件操作需要 --id（组件编号，可从 comp add 返回或设计器地址栏取得）')
    comp = (client.get('/dfm/funComp/form', {'id': args.id}).get('dfmFunComp') or {})
    if not comp:
        raise JeeSiteError('界面组件不存在：%s' % args.id)
    if args.action == 'show':
        return ok({'id': comp.get('id'), 'compCode': comp.get('compCode'),
                   'compName': comp.get('compName'), 'compTemplate': comp.get('compTemplate'),
                   'compDevice': comp.get('compDevice'), 'compSort': comp.get('compSort'),
                   'compConfig': decode_comp_config(comp.get('compConfig'))})
    # config：用文件里的 JSON 覆盖 compConfig（保存时按平台要求做 Base64 编码）
    if not args.file:
        raise JeeSiteError('写入组件配置需要 --file（设计器 JSON 文件）')
    comp['compConfig'] = encode_comp_config(load_json(args.file))
    client.save_fun_comp(comp, is_new=False, comp_id=args.id)
    log('[ OK ] 界面组件配置已更新：%s' % comp.get('compCode'))
    return ok({'id': args.id, 'compCode': comp.get('compCode'), 'configUpdated': True})


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(description='JeeSite 数据功能与动态界面工具（三类）')
    add_common_args(parser)
    groups = parser.add_subparsers(dest='group', required=True)

    fun = groups.add_parser('fun', help='功能：create / update / list / delete')
    fun.add_argument('action', choices=['create', 'update', 'list', 'delete'])
    fun.add_argument('--code', help='功能编码')
    fun.add_argument('--entity-name', dest='entity_name', help='创建功能所用实体名')
    fun.add_argument('--name', help='功能名称')
    fun.add_argument('--title', help='功能标题')
    fun.add_argument('--permission', help='权限标识')
    fun.add_argument('--tpl', help='模板分类：crud_main / crud_index / crud_tree')
    fun.add_argument('--category', help='业务分类编码')
    fun.add_argument('--remarks', help='备注')
    fun.add_argument('--keyword', help='列表查询关键字')
    fun.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    fun.set_defaults(handler=cmd_fun)

    relation = groups.add_parser('relation', help='功能关联实体（主子表）：list / add / remove')
    relation.add_argument('action', choices=['list', 'add', 'remove'])
    relation.add_argument('--fun-code', dest='fun_code', help='功能编码')
    relation.add_argument('--target-entity', dest='target_entity', help='子表实体名')
    relation.add_argument('--rel-type', dest='rel_type', help='关联类型（用于多对多中间实体）')
    relation.add_argument('--fk-attr', dest='fk_attr', help='子实体中指向主表的外键属性名')
    relation.add_argument('--target-fk-attr', dest='target_fk_attr', help='多对多时指向目标实体的外键属性名')
    relation.add_argument('--id', help='关联记录主键（删除时用）')
    relation.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    relation.set_defaults(handler=cmd_relation)

    comp = groups.add_parser('comp', help='动态界面配置（功能组件）：add / show / config')
    comp.add_argument('action', choices=['add', 'show', 'config'])
    comp.add_argument('--fun-code', dest='fun_code', help='功能编码（新建时用）')
    comp.add_argument('--id', help='组件编号（查看/写配置时用）')
    comp.add_argument('--template', help='组件模版：list / form')
    comp.add_argument('--code', help='新增时的组件编码')
    comp.add_argument('--name', help='新增时的组件名称')
    comp.add_argument('--config', help='新增时直接写入的组件配置 JSON 字符串')
    comp.add_argument('--file', help='组件配置 JSON 文件')
    comp.add_argument('--dry-run', action='store_true', help='只打印负载不写库')
    comp.set_defaults(handler=cmd_comp)
    return parser


def main(argv=None):
    """命令行入口。"""
    args = build_parser().parse_args(argv)
    return run_command(args.handler, args)


if __name__ == '__main__':
    raise SystemExit(main())
