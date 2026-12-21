"""Read-only sandbox checks of the packaged 0.3.2 clients. No request bodies are logged."""
import concurrent.futures
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import certifi
from decouple import Config, RepositoryEnv

OUT = Path(__file__).resolve().parents[2]
BASE = "https://up4pay-test.updigital.co.mz/api/v1"
cfg = Config(RepositoryEnv(str(OUT.parent / "backend" / ".env")))
token = cfg("UP4PAY_BEARER_TOKEN").strip().removeprefix("Bearer ")
if not token.startswith("up4_pk_test") or cfg("UP4PAY_BASE_URL").rstrip("/") not in (BASE, BASE[:-7]):
    raise SystemExit("Sandbox configuration required")
env = {**os.environ, "UP4PAY_TOKEN": token}
for line in (OUT / "SHA256SUMS-up4pay-0.3.2.txt").read_text().splitlines():
    digest, name = line.split()
    if hashlib.sha256((OUT / name).read_bytes()).hexdigest().upper() != digest:
        raise SystemExit("Package checksum mismatch")

python = """
import os
from up4pay_client import Up4Pay, Up4PayError
api=Up4Pay(os.environ['UP4PAY_TOKEN'])
try:
    print('methods',len(api.list_methods()['metodos']))
    items=api.list_charges(limite=1)
    print('list',len(items))
    print('unresolved',len(api.list_unresolved_charges()))
    if items:
        ref=items[0]['referencia']
        obj=api.get_charge(ref)
        if obj.get('referencia')!=ref or obj.get('ambiente')!='SANDBOX': raise ValueError()
        print('detail SANDBOX OK')
except Up4PayError as e:
    print('HTTP',e.status)
    raise SystemExit(1)
"""
node = """
import {Up4Pay} from './package/index.js';
const api = new Up4Pay(process.env.UP4PAY_TOKEN);
try {
  console.log('methods',(await api.listMethods()).metodos.length);
  const items=await api.listCharges({limite:1});
  console.log('list',items.length);
  console.log('unresolved',(await api.listUnresolvedCharges()).length);
  if(items.length) {
    const ref=items[0].referencia, obj=await api.getCharge(ref);
    if(obj.referencia!==ref || obj.ambiente!=='SANDBOX') throw Error();
    console.log('detail SANDBOX OK');
  }
} catch(e) {console.log('HTTP',e.status ?? 'unknown');process.exitCode=1;}
"""
php = r"""
require 'src/Client.php';
$api=new Up4Pay\Client(getenv('UP4PAY_TOKEN'));
try {
  echo 'methods ',count($api->listMethods()['metodos']),PHP_EOL;
  $items=$api->listCharges(limite:1);
  echo 'list ',count($items),PHP_EOL;
  echo 'unresolved ',count($api->listUnresolvedCharges()),PHP_EOL;
  if($items) {
    $ref=$items[0]['referencia'];
    $obj=$api->getCharge($ref);
    if($obj['referencia']!==$ref || $obj['ambiente']!=='SANDBOX') throw new Exception();
    echo 'detail SANDBOX OK',PHP_EOL;
  }
} catch(Throwable $e) {echo 'HTTP ',$e->getCode(),PHP_EOL;exit(1);}
"""
def run(command):
    try:
        proc = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True, timeout=135)
        return proc.returncode, proc.stdout.strip()
    except subprocess.TimeoutExpired:
        return 1, "timeout"

with tempfile.TemporaryDirectory() as folder:
    for archive in ('up4pay-php-0.3.2.zip','up4pay-node-0.3.2.tgz'):
        subprocess.run(['tar','-xf',str(OUT/archive)], cwd=folder,check=True)
    env["PYTHONPATH"]=str(OUT/"up4pay_client-0.3.2-py3-none-any.whl")
    d=Path(os.environ["TEMP"])/"lineup-sdk-php82"
    commands = {
        'python':[sys.executable,'-c',python],
        'node':['node','--input-type=module','-e',node],
        'php':[str(d/'php.exe'),'-n','-d',f'extension_dir={d}/ext','-d','extension=curl',
               '-d','curl.cainfo='+certifi.where(),'-d','display_errors=0','-r',php]
    }
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results=list(pool.map(run,commands.values()))
    for name, (rc, output) in zip(commands,results):
        print(name,rc,output)
    sys.exit(int(any(rc for rc,_ in results)))
