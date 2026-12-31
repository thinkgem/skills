#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一类工具 + 公共模块：系统基础数据（sys_tools.py）

本文件同时承担两个职责：
1. 公共模块：JeeSiteClient 客户端（登录、会话、JSON 请求、字典/模块/分类查询、各对象接口封装），
   dbm_tools.py、dfm_tools.py、auto_build.py 统一 from sys_tools import ... 复用，不再单独维护客户端文件。
2. 一类命令：登录/登出、创建模块、创建菜单、创建字典，以及用户、机构、角色、员工、岗位、公司、
   区域、菜单等 sys 基础数据查询。

环境变量：
    JS_ADMIN_BASE   后端接口前缀，默认 http://127.0.0.1:3100/js/a
    JS_USERNAME     登录账号，默认 system
    JS_PASSWORD     登录密码，默认 admin

用法：
    python3 scripts/sys_tools.py login
    python3 scripts/sys_tools.py logout
    python3 scripts/sys_tools.py module list
    python3 scripts/sys_tools.py module add --code sales --name 销售管理 --main-class com.jeesite.modules.sales.web.SalesOrderController
    python3 scripts/sys_tools.py menu tree
    python3 scripts/sys_tools.py menu add --name 销售管理 --module test --sort 9000
    python3 scripts/sys_tools.py menu add --name 销售订单 --href /test/aiSalesOrder/list --module test --parent <目录菜单menuCode> --permission test:aiSalesOrder:view
    python3 scripts/sys_tools.py dict add-type --type sales_order_status --name 订单状态
    python3 scripts/sys_tools.py dict add-data --type sales_order_status --value 1 --label 待付款 --sort 10
    python3 scripts/sys_tools.py dict list --type sales_order_status
    python3 scripts/sys_tools.py query users --keyword admin
    python3 scripts/sys_tools.py query offices --tree

说明：
    接口统一带 x-ajax: json、x-requested-with: XMLHttpRequest 头，
    这是后端在「页面渲染」与「返回 JSON」之间切换的依据，缺了会拿到 HTML 页面。

退出码：0 成功；2 参数或接口失败。
"""

import argparse
import base64
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

# 接口返回标识
RESULT_TRUE = 'true'
RESULT_FALSE = 'false'
RESULT_LOGIN = 'login'

# 建表状态：8=创建（执行 DDL），9=暂存（只存模型）
STATUS_CREATE = '8'
STATUS_DRAFT = '9'
STATUS_NORMAL = '0'

# 列类型字典母版值（dictColumnType），realColumnType 才是实际长度
TYPE_DICT_MASTER = {
    'varchar': 'varchar(100)', 'nvarchar': 'nvarchar(100)', 'char': 'char(1)',
    'int': 'int', 'integer': 'int', 'bigint': 'bigint',
    'decimal': 'decimal(10,2)', 'numeric': 'decimal(10,2)',
    'date': 'date', 'datetime': 'datetime', 'timestamp': 'datetime',
    'blob': 'blob', 'text': 'longtext', 'longtext': 'longtext',
}

# 不带长度/精度的类型
TYPE_WITHOUT_LENGTH = ('int', 'integer', 'bigint', 'date', 'datetime', 'timestamp',
                       'blob', 'text', 'longtext')


class JeeSiteError(Exception):
    """接口返回失败、会话过期、参数校验不通过时抛出的异常。"""


def log(message):
    """向标准错误打印进度信息，保证标准输出只有可解析的 JSON。"""
    print(message, file=sys.stderr, flush=True)


def ok(data=None, **extra):
    """统一成功输出结构。"""
    result = {'result': True}
    if data is not None:
        result['data'] = data
    result.update(extra)
    return result


def pascal_case(text):
    """sales_order -> SalesOrder。"""
    parts = re.split(r'[_\-\s]+', str(text or '').strip())
    return ''.join(p[:1].upper() + p[1:] for p in parts if p)


def camel_case(text):
    """sales_order -> salesOrder。"""
    name = pascal_case(text)
    return name[:1].lower() + name[1:] if name else name


def table_suffix(table_name):
    """取表名业务后缀：sales_order -> order（跳过纯数字段）。"""
    parts = [p for p in str(table_name or '').split('_') if p]
    for part in reversed(parts):
        if not re.match(r'^[0-9]+$', part):
            return part
    return parts[-1] if parts else ''


def parse_column_type(type_text, length=None, decimal=None):
    """
    解析列类型写法，返回 (基础类型, 实际类型串, 字典母版值)。
    参数 type_text: varchar / varchar(200) / decimal(19,4)；
    参数 length/decimal: 类型串没写括号时的长度、小数位。
    """
    base = str(type_text or 'varchar').strip().lower()
    match = re.match(r'^([a-zA-Z]+)\s*(?:\(([^)]*)\))?$', base)
    if not match:
        raise JeeSiteError('列类型写法不支持：%s' % type_text)
    base = match.group(1)
    inner = (match.group(2) or '').strip()
    if base not in TYPE_DICT_MASTER:
        raise JeeSiteError('列类型不支持：%s（可用：%s）' % (base, '、'.join(sorted(TYPE_DICT_MASTER))))
    if base in TYPE_WITHOUT_LENGTH:
        return base, base, TYPE_DICT_MASTER[base]
    if length is None and decimal is None and inner:
        parts = [p.strip() for p in inner.split(',') if p.strip()]
        length = parts[0] if parts else None
        decimal = parts[1] if len(parts) > 1 else None
    if base in ('decimal', 'numeric'):
        if decimal is None:
            real = '%s(%s)' % (base, length if length is not None else 10)
        else:
            real = '%s(%s,%s)' % (base, length if length is not None else 10, decimal)
    elif length is not None:
        real = '%s(%s)' % (base, length)
    else:
        real = base
    return base, real, TYPE_DICT_MASTER[base]


def load_json(path):
    """读取 JSON 文件，- 表示标准输入。"""
    if path == '-':
        return json.load(sys.stdin)
    with open(path, 'r', encoding='utf-8') as handle:
        return json.load(handle)


def run_command(handler, args):
    """
    统一执行命令并输出 JSON。
    参数 handler: 接收 (args, client) 的函数；返回可序列化结果；
    参数 args: 已解析的命令行参数。返回进程退出码。
    """
    client = JeeSiteClient(getattr(args, 'base', None), getattr(args, 'username', None),
                           getattr(args, 'password', None))
    try:
        output = handler(args, client)
    except JeeSiteError as error:
        print(json.dumps({'result': False, 'message': str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def add_common_args(parser):
    """给子命令解析器挂上登录相关公共参数。"""
    parser.add_argument('--base', help='接口前缀，如 http://127.0.0.1:3100/js/a')
    parser.add_argument('--username', help='登录账号，默认取 JS_USERNAME 或 system')
    parser.add_argument('--password', help='登录密码，默认取 JS_PASSWORD 或 admin')
    return parser


class JeeSiteClient(object):
    """JeeSite 后端接口客户端：登录、Cookie 会话、JSON 接口与常用对象操作。"""

    def __init__(self, base=None, username=None, password=None, timeout=60):
        """参数 base/username/password 缺省时分别读 JS_ADMIN_BASE / JS_USERNAME / JS_PASSWORD。"""
        self.base = (base or os.environ.get('JS_ADMIN_BASE') or 'http://127.0.0.1:3100/js/a').rstrip('/')
        self.username = username or os.environ.get('JS_USERNAME') or 'system'
        self.password = password if password is not None else (os.environ.get('JS_PASSWORD') or 'admin')
        self.timeout = timeout
        self.cookie = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookie))
        self.logged = False
        self._cache = {}

    # ------------------------------------------------------------ 基础请求

    def _request(self, method, path, params=None, data=None, form=None,
                 retry=True, expect_json=True):
        """
        发送请求并解析结果。
        参数 method: GET / POST；path: 相对接口前缀路径；
        params: URL 查询参数；data: JSON 体；form: 表单体；
        retry: 会话过期时是否自动重登重试；expect_json: False 时按纯文本返回。
        """
        url = self.base + path
        if params:
            pairs = [(k, v) for k, v in params.items() if v is not None]
            if pairs:
                url += ('&' if '?' in url else '?') + urllib.parse.urlencode(pairs)
        headers = {'Accept': 'application/json', 'x-ajax': 'json',
                   'x-requested-with': 'XMLHttpRequest'}
        body = None
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json;charset=UTF-8'
        elif form is not None:
            body = urllib.parse.urlencode(form).encode('utf-8')
            headers['Content-Type'] = 'application/x-www-form-urlencoded;charset=UTF-8'
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read().decode('utf-8', 'replace')
                status = response.status
        except urllib.error.HTTPError as error:
            raw = error.read().decode('utf-8', 'replace')
            status = error.code
        except urllib.error.URLError as error:
            raise JeeSiteError('无法连接 JeeSite 服务（%s）：%s' % (self.base, error.reason))
        try:
            result = json.loads(raw)
        except ValueError:
            if not expect_json:
                return raw.strip()
            raise JeeSiteError('接口返回非 JSON（HTTP %s）：%s' % (status, raw[:200]))
        if isinstance(result, dict):
            flag = result.get('result')
            if flag == RESULT_LOGIN:
                if retry and self.username:
                    log('[WARN] 会话已过期，重新登录后重试：%s' % path)
                    self.login()
                    return self._request(method, path, params, data, form,
                                         retry=False, expect_json=expect_json)
                raise JeeSiteError('登录信息已过期，请检查账号密码：%s' % path)
            if flag == RESULT_FALSE:
                raise JeeSiteError(result.get('message') or ('接口调用失败：%s' % path))
        return result

    def get(self, path, params=None):
        """GET 请求（自动登录）。"""
        self.ensure_login()
        return self._request('GET', path, params=params)

    def post_json(self, path, data, params=None):
        """JSON 体 POST（对应前端 defHttp.postJson）。"""
        self.ensure_login()
        return self._request('POST', path, params=params, data=data)

    def post_form(self, path, form=None, params=None):
        """表单体 POST（对应前端 defHttp.post）。"""
        self.ensure_login()
        return self._request('POST', path, params=params, form=form or {})

    # ------------------------------------------------------------ 登录 / 登出

    def login(self):
        """登录并保存会话 Cookie，返回登录结果。"""
        result = self._request('POST', '/login', form={
            'username': base64.b64encode(self.username.encode('utf-8')).decode('ascii'),
            'password': base64.b64encode(self.password.encode('utf-8')).decode('ascii'),
        }, retry=False)
        if not isinstance(result, dict) or result.get('result') != RESULT_TRUE:
            raise JeeSiteError('登录失败：%s' % (result.get('message') if isinstance(result, dict) else result))
        self.logged = True
        self._cache = {}
        return result

    def ensure_login(self):
        """首次调用接口前完成登录。"""
        if not self.logged:
            self.login()

    def logout(self):
        """退出登录。"""
        self.ensure_login()
        result = self.get('/logout')
        self.logged = False
        return result

    def current_user(self):
        """读取当前登录用户信息（含权限）。"""
        return self.get('/index')

    # ------------------------------------------------------------ 基础数据

    def module_list(self):
        """归属模块列表（来自建表表单，避免额外接口）。"""
        if 'module' not in self._cache:
            self._cache['module'] = self.get('/sys/module/listData',
                                             {'pageNo': 1, 'pageSize': 200}).get('list') or []
        return self._cache['module']

    def category_list(self):
        """业务分类树（表/实体/功能共用）。"""
        if 'category' not in self._cache:
            self._cache['category'] = self.get('/biz/bizCategory/treeData') or []
        return self._cache['category']

    def datasource_list(self):
        """数据源列表。"""
        if 'ds' not in self._cache:
            self._cache['ds'] = self.get('/dbm/dbmDatasource/treeData') or []
        return self._cache['ds']

    def dict_list(self, dict_type):
        """按字典类型读取字典项。"""
        return self.post_form('/sys/dictData/listData', form={'dictType': dict_type}) or []

    def pinyin(self, text):
        """中文转拼音首字母（客户名称 -> khmc），失败返回空串。"""
        if not text:
            return ''
        self.ensure_login()
        try:
            value = self._request('POST', '/dbm/dbmTable/getPinyin',
                                  form={'text': text}, expect_json=False)
        except JeeSiteError:
            return ''
        return value.strip() if isinstance(value, str) else ''

    def common_columns(self, group):
        """取常用字段组的公共列定义（status / office / tree 等）。"""
        return self.get('/dbm/dbmTableColumn/getCommonColumns', {'value': group}) or []

    # ------------------------------------------------------------ 数据表

    def table_form(self, table_id=None):
        """建表/改表表单（返回 moduleList 与 dbmTable 默认值）。"""
        params = {'id': table_id} if table_id else None
        return self.get('/dbm/dbmTable/form', params)

    def check_table_name(self, table_name, ds_code='default', old_table_name=''):
        """校验表名是否可用。"""
        return bool(self.get('/dbm/dbmTable/checkTableName', {
            'oldTableName': old_table_name, 'tableName': table_name, 'dsCode': ds_code}))

    def save_table(self, payload, is_new=True, table_id=''):
        """保存数据表：新增 / 编辑（编辑需带 dataMap.modifyReason）。"""
        return self.post_json('/dbm/dbmTable/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': table_id})

    def find_table(self, table_name, ds_code=None):
        """按表名精确查一条数据表记录，找不到返回 None。"""
        for row in self.list_tables(table_name):
            if row.get('tableName') == table_name:
                return row
        return None

    def list_tables(self, keyword=None, page_size=100):
        """数据表列表，keyword 按表名模糊匹配。"""
        params = {'pageNo': 1, 'pageSize': page_size}
        if keyword:
            params['tableName_like'] = keyword
        return self.post_json('/dbm/dbmTable/listData', params).get('list') or []

    def delete_table(self, table_id, sync_to_db=True):
        """删除数据表（sync_to_db=True 同步删除物理表）。"""
        return self.get('/dbm/dbmTable/delete',
                        {'id': table_id, 'isSyncToDb': 'true' if sync_to_db else 'false'})

    # ------------------------------------------------------------ 表索引

    def table_index_form(self, table_id):
        """索引维护表单默认值（参数为表主键 id，返回表头 + 索引列表）。"""
        return self.get('/dbm/dbmTableIndex/form', {'id': table_id})

    def index_name(self, table_name):
        """按表名生成默认索引名（接口返回纯文本）。"""
        self.ensure_login()
        value = self._request('GET', '/dbm/dbmTableIndex/getIndexName',
                              params={'tableName': table_name}, expect_json=False)
        return value.strip() if isinstance(value, str) else ''

    def save_table_index(self, payload, is_new=True, index_id=''):
        """保存表索引（新增/编辑，编辑需带 dataMap.modifyReason）。"""
        return self.post_json('/dbm/dbmTableIndex/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': index_id})

    # ------------------------------------------------------------ 数据实体

    def entity_form(self, table_id=None, table_alias='a', extra=None):
        """实体表单：带 table.id 且 syncTableToEntity=true 时按表结构生成属性。"""
        params = {}
        if table_id:
            params.update({'table.id': table_id, 'tableAlias': table_alias,
                           'syncTableToEntity': 'true'})
        params.update(extra or {})
        return self.get('/dbm/entity/form', params)

    def check_entity_name(self, entity_name, old_entity_name=''):
        """校验实体名称是否可用。"""
        return bool(self.get('/dbm/entity/checkEntityName',
                             {'oldEntityName': old_entity_name, 'entityName': entity_name}))

    def save_entity(self, payload, is_new=True, entity_id=''):
        """保存数据实体（含属性、联表、查询条件、默认排序）。"""
        return self.post_json('/dbm/entity/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': entity_id})

    def find_entity(self, entity_name):
        """按实体名精确查一条实体记录。"""
        for row in self.list_entities(entity_name):
            if row.get('entityName') == entity_name:
                return row
        return None

    def list_entities(self, keyword=None, page_size=100):
        """实体列表，keyword 按实体名模糊匹配。"""
        params = {'pageNo': 1, 'pageSize': page_size}
        if keyword:
            params['entityName_like'] = keyword
        return self.post_json('/dbm/entity/listData', params).get('list') or []

    def delete_entity(self, entity_id):
        """删除数据实体。"""
        return self.get('/dbm/entity/delete', {'id': entity_id})

    def entity_join_form(self, entity_id, join_entity_id):
        """联表配置默认值（含被联实体的属性列表）。"""
        return self.get('/dbm/entityJoin/form',
                        {'entity.id': entity_id, 'joinEntity.id': join_entity_id})

    # ------------------------------------------------------------ 数据功能

    def fun_form(self, entity_id=None):
        """功能表单默认值：按实体自动生成编码、名称、标题、权限标识。"""
        return self.get('/dfm/fun/form', {'entity.id': entity_id} if entity_id else None)

    def check_fun_code(self, fun_code, old_fun_code=''):
        """校验功能编码是否可用。"""
        return bool(self.get('/dfm/fun/checkFunCode', {'oldFunCode': old_fun_code, 'funCode': fun_code}))

    def save_fun(self, payload, is_new=True, fun_id=''):
        """保存数据功能（含关联实体 funRelationList）。"""
        return self.post_json('/dfm/fun/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': fun_id})

    def find_fun(self, fun_code):
        """按功能编码精确查一条功能记录。"""
        for row in self.list_funs(fun_code):
            if row.get('funCode') == fun_code:
                return row
        return None

    def list_funs(self, keyword=None, page_size=100):
        """功能列表，keyword 在本地按编码/名称过滤（该列表接口无模糊参数）。"""
        rows = self.post_json('/dfm/fun/listData', {'pageNo': 1, 'pageSize': 200}).get('list') or []
        if keyword:
            text = keyword.lower()
            rows = [r for r in rows
                    if text in str(r.get('funCode') or '').lower()
                    or text in str(r.get('funName') or '').lower()]
        return rows[:page_size]

    def delete_fun(self, fun_id):
        """删除数据功能。"""
        return self.get('/dfm/fun/delete', {'id': fun_id})

    # ------------------------------------------------------------ 界面组件

    def fun_comp_form(self, fun_id):
        """功能组件表单默认值（含可用组件模版列表）。"""
        return self.get('/dfm/funComp/form', {'fun.id': fun_id})

    def list_fun_comps(self, fun_id):
        """查询某功能下的界面组件（列表接口是 POST listData，status 传空表示不过滤）。"""
        return self.post_json('/dfm/funComp/listData',
                              {'fun.id': fun_id, 'status': ''}).get('list') or []

    def save_fun_comp(self, payload, is_new=True, comp_id=''):
        """保存功能组件（compConfig 为 Base64 后的设计器 JSON）。"""
        return self.post_json('/dfm/funComp/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': comp_id})

    # ------------------------------------------------------------ 系统数据

    def save_module(self, payload, is_new=True, module_code=''):
        """保存系统模块。"""
        return self.post_json('/sys/module/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'moduleCode': module_code})

    def save_menu(self, payload, is_new=True, menu_code=''):
        """保存菜单。"""
        return self.post_json('/sys/menu/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'menuCode': menu_code})

    def save_dict_type(self, payload, is_new=True, dict_type_id=''):
        """保存字典类型。"""
        return self.post_json('/sys/dictType/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'id': dict_type_id})

    def save_dict_data(self, payload, is_new=True, dict_code=''):
        """保存字典数据（字典项）。"""
        return self.post_json('/sys/dictData/save', payload,
                              {'isNewRecord': 'true' if is_new else 'false', 'dictCode': dict_code})

    def list_data(self, path, params=None, page=True):
        """通用列表查询：path 为 /sys/user 这类前缀；兼容分页对象与数组两种返回。"""
        query = {'pageNo': 1, 'pageSize': 100}
        query.update(params or {})
        if not page:
            return self.get(path + '/list', params) or []
        data = self.post_json(path + '/listData', query)
        if isinstance(data, list):
            return data
        return data.get('list') or []


# 各类基础数据的查询路径：group -> (接口前缀, 是否树形)
QUERY_TARGETS = {
    'users': ('/sys/user', False),
    'employees': ('/sys/employee', False),
    'offices': ('/sys/office', True),
    'companies': ('/sys/company', True),
    'roles': ('/sys/role', False),
    'posts': ('/sys/post', True),
    'areas': ('/sys/area', True),
    'modules': ('/sys/module', False),
    'dict-types': ('/sys/dictType', True),
    'menus': ('/sys/menu', True),
}


def cmd_login(args, client):
    """登录并返回当前用户、角色与权限概要。"""
    result = client.login()
    user = result.get('user') or {}
    return ok({
        'loginCode': user.get('loginCode'),
        'userName': user.get('userName'),
        'userType': user.get('userType'),
        'currentCorpCode': result.get('currentCorpCode'),
        'sysCode': result.get('sysCode'),
        'version': result.get('version'),
        'base': client.base,
    })


def cmd_logout(args, client):
    """退出登录。"""
    client.logout()
    return ok({'logout': True})


def cmd_module(args, client):
    """模块：list 查询 / add 新增 / delete 删除。"""
    if args.action == 'list':
        rows = client.module_list()
        return ok([{k: r.get(k) for k in ('moduleCode', 'moduleName', 'packageName',
                                         'mainClassName', 'status')} for r in rows])
    if args.action == 'delete':
        if not args.code:
            raise JeeSiteError('删除模块需要 --code')
        return ok(client.get('/sys/module/delete', {'moduleCode': args.code}))
    # add：必填项按平台模块表单校验：模块名称、模块编码、主类名、包名、排序
    if not (args.code and args.name):
        raise JeeSiteError('新增模块需要 --code 与 --name')
    payload = {
        'moduleCode': args.code,
        'moduleName': args.name,
        'packageName': args.package or 'com.jeesite.modules',
        'mainClassName': args.main_class or '',
        'moduleSort': args.sort or 100,
        'description': args.description or '',
        'currentVersion': args.version or '',
        'isEnable': '1',
        'genBaseDir': args.gen_base_dir or '',
        'genFrontDir': args.gen_front_dir or '',
        'tplCategory': args.tpl_category or '',
    }
    if not payload['mainClassName']:
        raise JeeSiteError('新增模块需要 --main-class（模块主类全名，如 com.jeesite.modules.sales.web.xxxController）')
    result = client.save_module(payload, is_new=True)
    log('[ OK ] 模块已创建：%s' % args.code)
    return ok({'moduleCode': args.code, 'message': result.get('message')})


def cmd_menu(args, client):
    """菜单：list/tree 查询、add 新增、delete 删除。"""
    if args.action in ('list', 'tree'):
        rows = client.get('/sys/menu/treeData') if args.action == 'tree' \
            else client.list_data('/sys/menu', {'menuCode_like': args.keyword} if args.keyword else None)
        return ok(rows)
    if args.action == 'delete':
        if not args.code:
            raise JeeSiteError('删除菜单需要 --code')
        return ok(client.get('/sys/menu/delete', {'menuCode': args.code}))
    # add：新增菜单（--href 省略即目录菜单；parentCode 缺省 0 为顶级菜单）
    if not args.name:
        raise JeeSiteError('新增菜单需要 --name；业务菜单再给 --href，目录菜单留空即可')
    form = client.get('/sys/menu/form', {'parentCode': args.parent or '0'})
    menu = dict(form.get('menu') or {})
    menu.update({
        'parentCode': args.parent or '0',
        'menuType': args.type or '1',
        'menuNameRaw': args.name,
        'menuHref': args.href or '',
        'moduleCodes': args.module or menu.get('moduleCodes') or '',
        'treeSort': args.sort if args.sort is not None else menu.get('treeSort'),
        'weight': args.weight if args.weight is not None else menu.get('weight'),
        'permission': args.permission or '',
        'isShow': '0' if args.hide else '1',
        'sysCode': menu.get('sysCode') or 'default',
        'remarks': args.description or '',
    })
    if not menu.get('moduleCodes'):
        raise JeeSiteError('新增菜单需要 --module（归属模块编码）')
    result = client.save_menu(menu, is_new=True)
    kind = '菜单' if menu['menuHref'] else '目录菜单'
    log('[ OK ] %s已创建：%s（parentCode=%s）' % (kind, args.name, menu['parentCode']))
    return ok({'menuName': args.name, 'menuHref': menu['menuHref'],
               'parentCode': menu['parentCode'],
               'permission': menu.get('permission'), 'message': result.get('message')})


def cmd_dict(args, client):
    """字典：类型与字典项的查询、新增。"""
    if args.action == 'types':
        rows = client.get('/sys/dictType/treeData') or []
        return ok(rows)
    if args.action == 'list':
        if not args.type:
            raise JeeSiteError('查询字典项需要 --type')
        rows = client.dict_list(args.type)
        return ok([{k: r.get(k) for k in ('dictCode', 'dictLabel', 'dictValue', 'treeSort',
                                         'status')} for r in rows])
    if args.action == 'add-type':
        if not (args.type and args.name):
            raise JeeSiteError('新增字典类型需要 --type 与 --name')
        payload = {'dictName': args.name, 'dictType': args.type,
                   'isSys': '1' if args.sys else '0', 'remarks': args.description or ''}
        result = client.save_dict_type(payload, is_new=True)
        log('[ OK ] 字典类型已创建：%s' % args.type)
        return ok({'dictType': args.type, 'message': result.get('message')})
    if args.action == 'add-data':
        # 新增字典项：父级默认 0，排序号按 10 递增传入
        if not (args.type and args.value and args.label):
            raise JeeSiteError('新增字典项需要 --type --value --label')
        payload = {
            'dictType': args.type,
            'parentCode': args.parent or '0',
            'dictLabelRaw': args.label,
            'dictValue': args.value,
            'treeSort': args.sort if args.sort is not None else 10,
            'isSys': '1' if args.sys else '0',
            'description': args.description or '',
            'remarks': '',
        }
        result = client.save_dict_data(payload, is_new=True)
        log('[ OK ] 字典项已创建：%s = %s' % (args.type, args.value))
        return ok({'dictType': args.type, 'dictValue': args.value,
                   'dictLabel': args.label, 'message': result.get('message')})
    raise JeeSiteError('未知字典操作：%s' % args.action)


def cmd_query(args, client):
    """sys 基础数据查询：users / offices / roles / employees / posts / companies / areas / menus 等。"""
    target = QUERY_TARGETS.get(args.target)
    if not target:
        raise JeeSiteError('不支持查询：%s（可用：%s）' % (args.target, '、'.join(QUERY_TARGETS)))
    path, is_tree = target
    if args.tree or is_tree:
        return ok(client.get(path + '/treeData', {'pId': args.keyword} if args.keyword else None) or [])
    params = {}
    if args.keyword:
        # 各实体模糊查询参数名统一为 <字段>_like，这里按常见字段尝试
        params[args.field or 'name_like'] = args.keyword
    return ok(client.list_data(path, params))


def build_parser():
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(description='JeeSite 系统基础数据工具（一类）')
    add_common_args(parser)
    groups = parser.add_subparsers(dest='group', required=True)

    auth = groups.add_parser('login', help='登录并输出当前用户信息')
    auth.set_defaults(handler=cmd_login)
    auth = groups.add_parser('logout', help='退出登录')
    auth.set_defaults(handler=cmd_logout)

    module = groups.add_parser('module', help='模块：list / add / delete')
    module.add_argument('action', choices=['list', 'add', 'delete'])
    module.add_argument('--code', help='模块编码，如 sales')
    module.add_argument('--name', help='模块名称')
    module.add_argument('--package', help='包名，默认 com.jeesite.modules')
    module.add_argument('--main-class', dest='main_class', help='模块主类全名')
    module.add_argument('--sort', type=int, help='模块排序号，默认 100')
    module.add_argument('--description', help='模块描述')
    module.add_argument('--version', help='模块版本号')
    module.add_argument('--gen-base-dir', dest='gen_base_dir', help='后端代码生成目录')
    module.add_argument('--gen-front-dir', dest='gen_front_dir', help='前端代码生成目录')
    module.add_argument('--tpl-category', dest='tpl_category', help='模块模板分类')
    module.set_defaults(handler=cmd_module)

    menu = groups.add_parser('menu', help='菜单：list / tree / add / delete')
    menu.add_argument('action', choices=['list', 'tree', 'add', 'delete'])
    menu.add_argument('--code', help='菜单编码（删除时用）')
    menu.add_argument('--name', help='菜单名称')
    menu.add_argument('--href', help='菜单地址，如 /test/aiSalesOrder/list；省略则建为目录菜单')
    menu.add_argument('--parent', help='上级菜单编码（menu tree 的 id），默认 0 即顶级菜单')
    menu.add_argument('--module', help='归属模块编码')
    menu.add_argument('--permission', help='权限标识，如 test:aiSalesOrder:view')
    menu.add_argument('--type', help='菜单类型字典值，默认 1')
    menu.add_argument('--sort', type=int, help='排序号')
    menu.add_argument('--weight', type=int, help='菜单权重')
    menu.add_argument('--hide', action='store_true', help='是否隐藏菜单')
    menu.add_argument('--description', help='备注')
    menu.add_argument('--keyword', help='列表查询关键字')
    menu.set_defaults(handler=cmd_menu)

    dictionary = groups.add_parser('dict', help='字典：types / list / add-type / add-data')
    dictionary.add_argument('action', choices=['types', 'list', 'add-type', 'add-data'])
    dictionary.add_argument('--type', help='字典类型编码')
    dictionary.add_argument('--name', help='字典类型名称')
    dictionary.add_argument('--value', help='字典项值')
    dictionary.add_argument('--label', help='字典项标签')
    dictionary.add_argument('--parent', help='上级字典项编码，默认 0')
    dictionary.add_argument('--sort', type=int, help='排序号，默认 10')
    dictionary.add_argument('--sys', action='store_true', help='是否系统字典')
    dictionary.add_argument('--description', help='描述')
    dictionary.set_defaults(handler=cmd_dict)

    query = groups.add_parser('query', help='基础数据查询')
    query.add_argument('target', choices=sorted(QUERY_TARGETS.keys()))
    query.add_argument('--keyword', help='关键字（树形数据时作为上级编码 pId）')
    query.add_argument('--field', help='模糊查询字段名，默认 name_like')
    query.add_argument('--tree', action='store_true', help='强制走 treeData 接口')
    query.set_defaults(handler=cmd_query)
    return parser


def main(argv=None):
    """命令行入口。"""
    args = build_parser().parse_args(argv)
    return run_command(args.handler, args)


if __name__ == '__main__':
    raise SystemExit(main())
