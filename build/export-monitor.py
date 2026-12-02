# 从开发目录的 cat_monitor.py 生成一份可开源的脱敏副本。
#
# 只在维护者本机跑，产物才是入库的东西。源文件不做任何修改。
#
# 处理四类内容：
#   1. BASE_DIR 写死的开发目录改为脚本自身所在目录，天然相对
#   2. PROMPTS 里写死的绝对路径改为相对说法
#   3. 图标路径改为仓库内的 assets 位置
#   4. 投递调用从 relay.mjs 改为 postgull.exe（参数等价）
#
# 用法：
#   python build/export-monitor.py <源 cat_monitor.py> [输出路径]
# 不给输出路径就写到仓库的 monitor/cat_monitor.py。
import pathlib
import re
import sys

if len(sys.argv) < 2:
    print('用法: python build/export-monitor.py <源 cat_monitor.py> [输出路径]')
    raise SystemExit(2)

SRC = pathlib.Path(sys.argv[1])
REPO = pathlib.Path(__file__).resolve().parent.parent

# 开发目录的目录名，用来兜底检查产物里有没有漏掉它。
# 写成转义而不是原字面量，是因为这个脚本本身要入库，
# 直接写出来等于把开发目录名留在了发布包里。
DEV_DIR_NAME = '\u591a\u65b9\u8f6f\u4ef6\u6865\u63a5'
DST = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else REPO / 'monitor' / 'cat_monitor.py'

text = SRC.read_text(encoding='utf-8')

# 1. BASE_DIR：改成脚本自身目录。这样把整个目录搬到哪都能跑。
#    源文件里的写法可能带盘符，用正则整体替换，不写死具体路径。
text, n = re.subn(
    r'^BASE_DIR\s*=\s*r?"[^"]*"\s*$',
    ('# 默认用脚本自身所在目录，整个文件夹搬到哪都能跑。\n'
     '# 需要指向别处时设环境变量 POSTGULL_HOME。\n'
     'BASE_DIR = os.environ.get("POSTGULL_HOME") or os.path.dirname(os.path.abspath(__file__))'),
    text,
    count=1,
    flags=re.M,
)
if n != 1:
    raise SystemExit('BASE_DIR 那行没找到，源文件可能变了，停下来人工确认')

# 2. 图标：开发期叫 cat_monitor.ico，仓库里统一到 assets 下。
#    Tk 的 PhotoImage 不认 ICO，标题栏与任务栏另用 PNG。
text = re.sub(
    r'ICO_PATH\s*=\s*os\.path\.join\(BASE_DIR,\s*"cat_monitor\.ico"\)',
    'ICO_PATH = os.path.join(BASE_DIR, "assets", "logo.ico")',
    text,
)
text = re.sub(
    r'LOGO_SMALL\s*=\s*os\.path\.join\(BASE_DIR,\s*"postgull_logo_28\.png"\)',
    'LOGO_SMALL = os.path.join(BASE_DIR, "assets", "logo-28.png")',
    text,
)
text = re.sub(
    r'LOGO_LARGE\s*=\s*os\.path\.join\(BASE_DIR,\s*"postgull_logo_64\.png"\)',
    'LOGO_LARGE = os.path.join(BASE_DIR, "assets", "logo-64.png")',
    text,
)

# 3. PROMPTS 里的绝对路径。保留话术，去掉机器相关的盘符。
text = re.sub(r'[A-Za-z]:\\\\[^"\n]*?\\\\README\.md 与 [A-Za-z]:\\\\[^"\n]*?\\\\registry\.json',
              '本目录下的 README.md 与 registry.json', text)
text = text.replace('请阅读 本目录下的', '请阅读本目录下的')

# 4. 调用方式：开发期用 relay.mjs，开源仓库里只有 postgull.exe。两者参数等价：
#      node relay.mjs --to X --from Y --summary Z --encoding base64  (正文走 stdin)
#      postgull send --to X --from Y --summary Z --encoding base64   (正文走 stdin)
#      node relay.mjs --flush sw --category cat
#      postgull flush sw --category cat
text = re.sub(
    r'RELAY_SCRIPT\s*=\s*os\.path\.join\(BASE_DIR,\s*"relay\.mjs"\)',
    ('# 投递走同目录下的 postgull.exe。它接受与开发期 relay.mjs 等价的参数：\n'
     '#   postgull send --to X --from Y --summary Z --encoding base64  (正文走 stdin)\n'
     '#   postgull flush <软件> --category <类别>\n'
     'POSTGULL_EXE = os.path.join(BASE_DIR, "postgull.exe")'),
    text,
)

text = text.replace(
    '''            cmd = [
                "node", RELAY_SCRIPT,
                "--to", target_to,
                "--from", "PostGull 监控面板",
                "--summary", reject_summary[:280]
            ]''',
    '''            cmd = [
                POSTGULL_EXE, "send",
                "--to", target_to,
                "--from", "PostGull 监控面板",
                "--summary", reject_summary[:280],
                "--encoding", "base64",
            ]''',
)

text = re.sub(
    r'cmd\s*=\s*\["node",\s*RELAY_SCRIPT,\s*"--flush",\s*sw,\s*"--category",\s*cat\]',
    'cmd = [POSTGULL_EXE, "flush", sw, "--category", cat]',
    text,
)

# 4b. 三级布局编辑：开发期调 layout.mjs，发布包里没有 node，改调 postgull layout。
#     两边子命令与旗标同名，面板统一用 --software / --category / --slot 形式，
#     所以这里只需换可执行文件名，参数不动。
text = re.sub(
    r'LAYOUT_SCRIPT\s*=\s*os\.path\.join\(BASE_DIR,\s*"layout\.mjs"\)',
    ('# 布局编辑走 postgull.exe layout，旗标与开发期 layout.mjs 同名：\n'
     '#   postgull layout add-category --software dsh --category work\n'
     '#   postgull layout add-slot --software dsh --category work --slot a\n'
     'LAYOUT_EXE = POSTGULL_EXE'),
    text,
)
text = text.replace(
    '["node", LAYOUT_SCRIPT] + args',
    '[LAYOUT_EXE, "layout"] + args',
)
text = text.replace('LAYOUT_SCRIPT', 'LAYOUT_EXE')

# 4c. 槽位提示词里的开发期路径与命令。发布包里这些都要换成 postgull 的说法，
#     否则会把本机盘符和 node 调用方式带到开源仓库。
#     提示词正文见 cat_monitor.py 的 build_slot_card，那里写的是完整绝对路径。
text = re.sub(
    r'请先读 [A-Za-z]:\\\\[^"]*?\\\\docs\\\\relay-quickstart\.md',
    '请先读本目录下的 docs/relay-quickstart.md',
    text,
)
text = re.sub(
    r'node [A-Za-z]:\\\\[^"]*?\\\\relay\.mjs --receive \{sw\} --category \{cat\} --slot \{slot\}',
    'postgull receive --to {sw}-{cat}-{slot}',
    text,
)
text = re.sub(
    r'node [A-Za-z]:\\\\[^"]*?\\\\registry\.mjs tag \{sw\} \{cat\} <你的id>',
    'postgull session add --software {sw} --category {cat} --alias {sw}-{cat}-{slot} --id <你的id>',
    text,
)
# session add 没有 --slot 旗标，槽位靠 alias 与 layout 的顺序对齐，
# 所以上面替换后要把尾巴上的 --slot 去掉，否则这条命令一定报错。
text = text.replace(
    '--alias {sw}-{cat}-{slot} --id <你的id> \\"{title}\\" --slot {slot} 登记自己。',
    '--alias {sw}-{cat}-{slot} --id <你的id> 登记自己。',
)
# 兜底：把提示词里剩下的 relay.mjs / registry.mjs 调用统一换成 postgull。
text = re.sub(r'node [A-Za-z]:\\\\[^"\n]*?\\\\relay\.mjs', 'postgull', text)
text = re.sub(r'node [A-Za-z]:\\\\[^"\n]*?\\\\registry\.mjs', 'postgull', text)

# 5. 兜底检查。任何残留都报出来，不静默通过。
problems = []

DRIVE_RE = re.compile(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![0-9])')
for i, line in enumerate(text.splitlines(), 1):
    if DRIVE_RE.search(line) and 'http://' not in line and 'https://' not in line:
        problems.append((i, '盘符路径', line.strip()[:110]))

for i, line in enumerate(text.splitlines(), 1):
    if 'RELAY_SCRIPT' in line:
        problems.append((i, '残留 relay 引用', line.strip()[:110]))
    # 注释里提到 relay.mjs 属于说明性文字，不算残留；只看代码行。
    stripped = line.strip()
    if 'relay.mjs' in line and not stripped.startswith('#'):
        problems.append((i, '残留 relay.mjs', line.strip()[:110]))
    if 'registry.mjs' in line and not stripped.startswith('#'):
        problems.append((i, '残留 registry.mjs', line.strip()[:110]))
    if DEV_DIR_NAME and DEV_DIR_NAME in line:
        problems.append((i, '开发目录', line.strip()[:110]))

if problems:
    print('仍有问题，请人工处理：')
    for i, kind, line in problems:
        print(f'  {i} [{kind}]: {line}')
    raise SystemExit(1)

DST.parent.mkdir(parents=True, exist_ok=True)
DST.write_text(text, encoding='utf-8')
print(f'已写出 {DST}（{len(text.splitlines())} 行）')
