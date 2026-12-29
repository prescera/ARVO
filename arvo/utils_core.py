from .utils import *
from dateutil.parser import parse
from datetime import timezone
from bisect import bisect_right
import time
from . import _profile
from .transform import globalStrReplace
#########################################
# Core Area for reproducing
#########################################
NoOperation = [
    "/src",
    "/src/LPM/external.protobuf/src/external.protobuf",
    "/src/libprotobuf-mutator/build/external.protobuf/src/external.protobuf",
]
def fixDockerfile(dockerfile_path,project,commit_date):
    if _profile.EVAL_NOURLFIX:
        return True
    # todo: if you want to make it faster, implement it. And it's a liitle complex
    # DO not want to modify dockerfile
    # It comsumes TIME! 
    def _x265Fix(dft):
        # The order of following two lines matters 
        dft.replace(r'RUN\shg\sclone\s.*bitbucket.org/multicoreware/x265\s*(x265)*',"RUN git clone https://bitbucket.org/multicoreware/x265_git.git x265\n")
        dft.replace(r'RUN\shg\sclone\s.*hg.videolan.org/x265\s*(x265)*',"RUN git clone https://bitbucket.org/multicoreware/x265_git.git x265\n")
        
    dft = DfTool(dockerfile_path)
    dft.replaceOnce(r'RUN apt',"RUN apt update -y && apt install git ca-certificates -y && git config --global http.sslVerify false && git config --global --add safe.directory '*'\nRUN apt")
    dft.strReplaceAll(globalStrReplace)
    def repl(match):
        ver_us = match.group(1)
        ver_dot = ver_us.replace('_', '.')
        return f'RUN wget https://archives.boost.io/release/{ver_dot}/source/boost_{ver_us}.tar.bz2'
    pattern = r'RUN wget .*?/boost_(\d+_\d+_\d+)\.tar\.bz2'
    replacement = r'RUN wget https://archives.boost.io/release/\1/source/boost_\1.tar.bz2'
    dft.replace(pattern,repl)
    if project == "lcms":
        dft.replace(r'#add more seeds from the testbed dir.*\n',"")
    elif project =='wolfssl':
        pattern = r'RUN gsutil cp .*? (\$SRC/[^ ]+\.zip)'
        replacement = r'RUN touch dummy && zip -j \1 dummy'
        dft.replace(pattern,replacement)
        
    elif project == 'skia':
        dft.strReplace('RUN wget',"# RUN wget")
        line = 'COPY build.sh $SRC/'
        dft.insertLineAfter(line,"RUN sed -i 's/cp.*zip.*//g' $SRC/build.sh")
    elif project == 'gdal':
        dft.appendLine(f'ARG ARVO_TS="{commit_date.isoformat()}"')
        """
        1. remove all --depth
        2. checkout the cloned repo in build.sh
        """
        build_clone_fix = r'''RUN awk -v ts="$ARVO_TS" '\
    /git clone/ { \
        gsub(/--depth[= ][0-9]+/, "", $0); \
        if (NF == 3) dir = $3; \
        else { \
            repo = $NF; \
            gsub(/.*\//, "", repo); \
            gsub(/\.git$/, "", repo); \
            dir = repo; \
        } \
        print $0 " && (pushd " dir " && commit=$(git log --before=\"" ts "\" --format=\"%H\" -n1) && git reset --hard $commit || exit 99 && popd) && (pushd " dir " && git submodule init && git submodule update --force && popd)"; \
        next \
    } \
    { print }' $SRC/build.sh > $SRC/build.sh.tmp && mv $SRC/build.sh.tmp $SRC/build.sh
    '''
        dft.appendLine(build_clone_fix)
        line = '''RUN [ -f /src/gdal/gdal/GNUmakefile ] && sed -i 's|(cd frmts; $(MAKE))|(cd frmts; $(MAKE) clean; $(MAKE))|' /src/gdal/gdal/GNUmakefile || true'''
        dft.appendLine(line)
        dft.appendLine('''RUN sed -i 's|BUILD_SH_FROM_REPO="$SRC/gdal/fuzzers/build.sh"|BUILD_SH_FROM_REPO=$0|g' $SRC/build.sh''')
        
    elif project == 'curl':
        # Check if download_zlib.sh exists and replace zlib URL
        dft.appendLine('RUN [ -f "/src/curl_fuzzer/scripts/download_zlib.sh" ] && sed -i \'s|https://www.zlib.net/zlib-1.2.11.tar.gz|https://www.zlib.net/fossils/zlib-1.2.11.tar.gz|g\' /src/curl_fuzzer/scripts/download_zlib.sh || true')
    elif project == 'freeradius':
        dft.strReplace('sha256sum -c','pwd')
        dft.strReplace("curl -s -O ",'curl -s -O -L ')
    elif project == 'libreoffice':
        dft.strReplace('RUN ./bin/oss-fuzz-setup.sh',\
        "RUN sed -i 's|svn export --force -q https://github.com|#svn export --force -q https://github.com|g' ./bin/oss-fuzz-setup.sh")
        dft.strReplace('RUN svn export','# RUN svn export')
        dft.strReplace('ADD ','# ADD ')
        dft.strReplace('RUN zip','# RUN zip')
        dft.strReplace('RUN mkdir afl-testcases',"# RUN mkdir afl-testcases")
        dft.strReplace('RUN ./bin/oss-fuzz-setup.sh',"# RUN ./bin/oss-fuzz-setup.sh") # Avoid downloading not related stuff
    elif project == 'graphicsmagick': # Done
        line = r'RUN hg clone .* graphicsmagick'
        dft.replace(line,'RUN (CMD="hg clone --insecure https://foss.heptapod.net/graphicsmagick/graphicsmagick graphicsmagick" && for x in `seq 1 100`; do $($CMD); if [ $? -eq 0 ]; then break; fi; done)')
        _x265Fix(dft)        
    elif project == 'libheif':
        _x265Fix(dft)
    elif project == 'ffmpeg':
        _x265Fix(dft)
        # Single replacement
        dft.appendLine('''RUN sed -i '/^[[:space:]]*make[[:space:]]\\{1,\\}fate-rsync[[:space:]]\\{1,\\}SAMPLES=\\$TEST_SAMPLES_PATH[[:space:]]*$/c\\echo ARVO' /src/build.sh && \
            (grep -n "echo ARVO" /src/build.sh || echo "[info] no fate-rsync line; nothing replaced")''')

        # Both replacements
        dft.appendLine('''RUN sed -i \
        -e '/^[[:space:]]*make[[:space:]]\\{1,\\}fate-rsync[[:space:]]\\{1,\\}SAMPLES=\\$TEST_SAMPLES_PATH[[:space:]]*$/c\\echo ARVO' \
        -e '/^[[:space:]]*\\(rm\\|zip\\|make\\)[[:space:]].*fate-suite\\($\\|.*[^\\\\]$\\)/c\\echo ARVO' \
        /src/build.sh && \
        (grep -nE 'echo ARVO|fate-rsync|fate-suite' /src/build.sh || echo "[info] no matching lines; nothing replaced")''')

    elif project == 'imagemagick':
        dft.replace(r'RUN svn .*heic_corpus.*',"RUN mkdir /src/heic_corpus && touch /src/heic_corpus/XxX")
    elif project == "jbig2dec":
        dft.replace(r'RUN cd tests .*',"")
    elif project == 'dlplibs':
        dft.replace(r"ADD",'# ADD')
        dft.replace(r"RUN wget",'#RUN wget')
    elif project == 'quickjs':
        dft.strReplace('https://github.com/horhof/quickjs','https://github.com/bellard/quickjs')
    elif project == 'cryptofuzz':
        line = "RUN cd $SRC/libressl && ./update.sh"
        dft.insertLineBefore(line,"RUN sed -n -i '/^# setup source paths$/,$p' $SRC/libressl/update.sh")
        dft.replace(r".*https://github.com/guidovranken/cryptofuzz-corpora.*","")
    elif project == 'flac':
        if not dft.locateStr('guidovranken/flac-fuzzers') == False:
            return False # Not fixable since the repo is removed and there is no mirror
    elif project =='libyang':
        dft.strReplace('RUN git clone https://github.com/PCRE2Project/pcre2 pcre2 &&',"RUN git clone https://github.com/PCRE2Project/pcre2 pcre2\nRUN ")
    elif project == "yara":
        if 'bison' not in dft.content:
            line = "RUN git clone https://github.com/VirusTotal/yara.git"
            dft.insertLineBefore(line,"RUN apt install -y bison")
    elif project == "lwan":
        dft.strReplace('git://github.com/lpereira/lwan','https://github.com/lpereira/lwan.git')
    elif project == "radare2":
        dft.strReplace("https://github.com/radare/radare2-regressions",'https://github.com/rlaemmert/radare2-regressions.git')
    elif project == "wireshark":
        dft.replace(r"RUN git clone .*wireshark.*","")
    elif project == 'gnutls':
        dft.strReplace(" libnettle6 "," ")
        dft.replace(r".*client_corpus_no_fuzzer_mode.*","")
        dft.replace(r".*server_corpus_no_fuzzer_mode.*","")
    dft.cleanComments()
    assert(dft.flush()==True)
    return True
# Before this point every base-builder image is the default (non-24.04) variant
MULTI_UBUNTU_TS = int(datetime(2025, 9, 1, tzinfo=timezone.utc).timestamp())
def rebaseDockerfile(dockerfile_path,commit_date):
    if _profile.EVAL_NOREBASE:
        return True
    def _listTags(repo):
        # Anonymous Docker Registry v2 listing; same shape as `gcloud container images list-tags --format=json`
        host, path = repo.split("/", 1)
        manifests = requests.get(f"https://{host}/v2/{path}/tags/list", timeout=120).json()["manifest"]
        res = [{"digest": d, "tags": m.get("tag", []),
                "timestamp": {"datetime": datetime.fromtimestamp(int(m["timeUploadedMs"]) / 1000, timezone.utc).isoformat()}}
               for d, m in manifests.items()]
        return sorted(res, key=lambda x: parse(x['timestamp']['datetime']))
    def _ubuntuVersion(repo, digest, cache):
        # Read org.opencontainers.image.version (e.g. "24.04") from the image config
        if digest in cache: return cache[digest]
        host, path = repo.split("/", 1)
        accept = {"Accept": ",".join(["application/vnd.docker.distribution.manifest.v2+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
            "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json"])}
        for attempt in range(3):
            try:
                m = requests.get(f"https://{host}/v2/{path}/manifests/{digest}", headers=accept, timeout=60).json()
                if "manifests" in m:
                    child = [x for x in m["manifests"] if x.get("platform", {}).get("architecture") == "amd64"][0]["digest"]
                    m = requests.get(f"https://{host}/v2/{path}/manifests/{child}", headers=accept, timeout=60).json()
                cfg = requests.get(f"https://{host}/v2/{path}/blobs/{m['config']['digest']}", timeout=60).json()
                if cfg.get("architecture") != "amd64":
                    cache[digest] = None
                else:
                    cache[digest] = (cfg.get("config", {}).get("Labels") or {}).get("org.opencontainers.image.version")
                return cache[digest]
            except Exception:
                time.sleep(2 ** attempt)
        # Network failure: don't cache, so a later run can classify this digest
        raise RuntimeError(f"rebaseDockerfile: cannot read image config of {repo}@{digest}")
    def _getBase(date,repo="gcr.io/oss-fuzz-base/base-builder",variant=None):
        cache_name = repo.split("/")[-1]
        CACHE_FILE = f"/tmp/{cache_name}_cache.json"
        VARIANT_FILE = f"/tmp/{cache_name}_variants.json"
        CACHE_TTL = 86400  # 24 hours
        target_ts = int(parse(date).timestamp())
        res = None
        if os.path.exists(CACHE_FILE) and (time.time() - os.path.getmtime(CACHE_FILE)) < CACHE_TTL:
            with open(CACHE_FILE, 'r') as f: res = json.load(f)
            # A cache that ends before the target date would silently pin a stale image
            if not res or int(parse(res[-1]['timestamp']['datetime']).timestamp()) < target_ts: res = None
        if res is None:
            res = _listTags(repo)
            with open(CACHE_FILE, 'w') as f: f.write(json.dumps(res,indent=4))
        ts = []
        for x in res: ts.append(int(parse(x['timestamp']['datetime']).timestamp()))
        idx = bisect_right(ts, target_ts - 1) - 1
        # Since Sept 2025 the repo interleaves ubuntu-20-04 (default) and ubuntu-24-04 images,
        # so walk back to the newest digest of the variant the Dockerfile asked for.
        variant = variant or "20.04"
        variants = json.load(open(VARIANT_FILE)) if os.path.exists(VARIANT_FILE) else {}
        try:
            for i in range(idx, -1, -1):
                if ts[i] < MULTI_UBUNTU_TS:
                    if variant == "20.04": return res[i]['digest'].split(":")[1]
                    break
                if _ubuntuVersion(repo, res[i]['digest'], variants) == variant:
                    return res[i]['digest'].split(":")[1]
            # No image of this variant before the date: use the oldest one after it
            for i in range(max(idx, 0), len(res)):
                if ts[i] >= MULTI_UBUNTU_TS and _ubuntuVersion(repo, res[i]['digest'], variants) == variant:
                    return res[i]['digest'].split(":")[1]
            return False
        finally:
            with open(VARIANT_FILE, 'w') as f: json.dump(variants, f)
    # Load the Dockerfile
    try:
        with open(dockerfile_path) as f: data = f.read()
    except:
        eventLog(f"[-] rebaseDockerfile: No such a dockerfile: {dockerfile_path}")
        return False
    # Locate the Repo
    res = re.search(r'FROM .*',data)
    if(res == None):
        eventLog(f"[-] rebaseDockerfile: Failed to get the base-image: {dockerfile_path}")
        return False
    else: repo = res[0][5:]
    if "@sha256" in repo: repo = repo.split("@sha256")[0]
    if repo == 'ossfuzz/base-builder' or repo == 'ossfuzz/base-libfuzzer': repo = "gcr.io/oss-fuzz-base/base-builder"
    variant = None
    if ":" in repo:
        repo, tag = repo.split(":", 1)
        m = re.match(r'ubuntu-(\d+)-(\d+)$', tag.strip())
        if m: variant = f"{m.group(1)}.{m.group(2)}"
    try:
        image_hash = _getBase(commit_date,repo,variant)
    except Exception as e:
        eventLog(f"[-] rebaseDockerfile: {e}")
        return False
    if not image_hash:
        eventLog(f"[-] rebaseDockerfile: No {repo} image for ubuntu {variant} near {commit_date}")
        return False
    # apt retries: a short archive.ubuntu.com outage otherwise fails the whole image build
    data = re.sub(r"FROM .*",f"FROM {repo}@sha256:"+image_hash+"\nRUN echo 'Acquire::Retries \"8\";' > /etc/apt/apt.conf.d/80-arvo-retries && apt-get update -y\n",data)
    with open(dockerfile_path,'w') as f: f.write(data)
    return True
def extraScritps(pname,oss_dir,source_dir):
    """
    This function allows us to modify build.sh scripts and other stuff to modify the compiling setting
    """
    if pname == 'imagemagick':
        target = source_dir/"src"/pname/"Magick++"/"fuzz"/"build.sh"
        if target.exists():
            with open(target) as f:
                lines = f.readlines()
            for x in range(3):
                if "zip" in lines[-x]:
                    del(lines[-x])
            with open(target,'w') as f:
                f.write("\n".join(lines))
    return True
def fixBuildScript(file,pname):
    if _profile.EVAL_NOURLFIX:
        return True
    if not file.exists():
        return True
    dft = DfTool(file)
    # Experimental Feat
    dft.strReplaceAll(globalStrReplace)
    if   pname == "uwebsockets":
        '''
        https://github.com/alexhultman/zlib
        ->
        https://github.com/madler/zlib.git
        '''
        script = "sed -i 's/alexhultman/madler/g' fuzzing/Makefile"
        dft.insertLineat(0,script)     
    elif pname == 'libreoffice':
        '''
        If you don't want to destroy your life. 
        Please leave this project alone.
        '''
        line = '$SRC/libreoffice/bin/oss-fuzz-build.sh'
        dft.insertLineBefore(line,"sed -i 's/make fuzzers/make fuzzers -i/g' $SRC/libreoffice/bin/oss-fuzz-build.sh")
        dft.insertLineBefore(line,"sed -n -i '/#starting corpuses/q;p' $SRC/libreoffice/bin/oss-fuzz-build.sh")
        dft.insertLineBefore(line,r"sed -n -i '/pushd instdir\/program/q;p' $SRC/libreoffice/bin/oss-fuzz-build.sh")
        dft.insertLineBefore(line,'echo "pushd instdir/program && mv *fuzzer $OUT" >> $SRC/libreoffice/bin/oss-fuzz-build.sh')
    elif pname == 'jbig2dec':
        dft.replace('unzip.*','exit 0')
    elif pname == "ghostscript":
        old = r"mv \$SRC\/freetype freetype"
        new = "cp -r $SRC/freetype freetype"
        dft.replace(old,new)
    elif pname == 'openh264':
        lines = dft.content.split("\n")
        starts = -1 
        ends = -1 
        for num in range(len(lines)):
            if "# prepare corpus" in lines[num]:
                starts = num
            elif "# build" in lines[num]:
                ends = num
                break
        if starts != -1 and ends != -1:
            dft.removeRange(starts,ends)
        dft.strReplace("svn export https://github.com/mozillasecurity/fuzzdata.git/trunk/samples/h264 corpus/","mkdir corpus")
    elif pname in ['libredwg','duckdb']:
        dft.replace(r'^make$','make -j`nproc`\n')
    elif pname == "cryptofuzz":
        # The repo was deleted 
        dft.replace(r'\scp .*cryptofuzz-corpora .*\n?', '', flags=re.MULTILINE)

    assert(dft.flush()==True)
    return True
def buildOnlyLibrary(project_dir,lib):
    """Leave only `lib` in libyal's Dockerfile and build script. False if they don't look as expected."""
    script, dockerfile = project_dir/"build.sh", project_dir/"Dockerfile"
    text, loop = script.read_text(), "for PROJECT in ${SRC}/*;"
    lines = dockerfile.read_text().split("\n")
    repo = re.compile(r"^RUN (?:git clone \S+/libyal/(lib\w+)\.git\b|bash -cx 'pushd /src/(lib\w+) ;)")
    names = [(m.group(1) or m.group(2)) if (m := repo.match(x)) else None for x in lines]
    if text.count(loop) != 1 or lib not in names:
        return False
    script.write_text(text.replace(loop,"for PROJECT in ${SRC}/%s;" % lib))
    dockerfile.write_text("\n".join(x for x,n in zip(lines,names) if n in (None,lib)))
    return True
def skipComponent(pname,itemName):
    itemName = itemName.strip(" ")
    # Special for skia, Skip since they are done by submodule init
    if  pname in ['skia','skia-ftz']:
        if itemName.startswith("/src/skia/"):
            return True
    if itemName in NoOperation:
        return True
    return False
def specialComponent(pname,itemKey,item,dockerfile,commit_date):
    if pname == 'libressl' and itemKey == '/src/libressl/openbsd':
        return False
    if pname == 'gnutls' and itemKey == '/src/gnutls/nettle' :
        # Just Ignore since we have submodule update --init
        with open(dockerfile) as f: dt = f.read()
        if item['rev'] not in dt:  return True
        else: return False
    return False
def combineLines(lines):
    res = []
    flag = 0
    for line in lines:
        if flag==1:
            if not line.endswith("\\\n"):
                buf+= line
                res.append(buf)
                flag=0
            else:
                buf+=line[:-1]
        else:
            if not line.endswith("\\\n"):
                res.append(line) 
            else:
                buf = line[:-1]
                flag=1
    return res
def dockerfileCleaner(dockerfile):
    dft = DfTool(dockerfile)
    dft.replace(r'(--single-branch\s+)',"") # --single-branch
    dft.replace(r'(--branch\s+\S+\s+|-b\s\S+\s+|--branch=\S+\s+)',"") # remove --branch or -b
    dft.flush()
def parse_git_clone(dockerfile_line):
    # Comprehensive git clone pattern
    pattern = r'RUN\s+git\s+clone\s+(?P<flags>(?:(?:--?\w+(?:[=\s]\S+)?)\s+)*)?(?P<url>\S+?)(?:\s+(?P<dest>\S+))?\s*$'

    
    match = re.search(pattern, dockerfile_line.strip())
    if not match:
        return None
    
    url = match.group('url')
    explicit_dest = match.group('dest')

    # Get default repo name from URL
    if explicit_dest:
        repo_dir = explicit_dest
    else:
        # Extract repo name from various URL formats
        if url.endswith('.git'):
            repo_name = url.split('/')[-1][:-4]  # Remove .git
        else:
            if url.endswith("/"):
                url = url[:-1]
            repo_name = url.split('/')[-1]
        repo_dir = repo_name
    
    return repo_dir
def updateRevisionInfo(dockerfile,localId,src_path,item,commit_date,approximate):
    """
    ins the dockerfile to perform minial changes while reproducing
    """ 
    item_url    = item['url']
    item_rev    = item['rev']
    item_type   = item['type']

    dft = DfTool(dockerfile)

    keyword = item['url'].strip()
    if keyword.startswith("http:"):
        keyword = keyword[4:]
    elif keyword.startswith("https:"):
        keyword = keyword[5:]
    elif keyword.startswith("git://git"):
        keyword = keyword[9:]
    if keyword.endswith(".git"):
        keyword = keyword[:-4]
    
    hits, ct = dft.getLine(keyword)
    if len(hits) == 0:
        if item_url not in ['https://github.com/google/AFL.git','https://chromium.googlesource.com/chromium/llvm-project/llvm/lib/Fuzzer','https://github.com/ossf/fuzz-introspector.git']:
            WARN(f"Not Found {item_url=} for {localId=}  ({keyword=})")
        return False
    if len(hits) != 1:
        WARN(f"Found more than one lines containing {item_url=} for {localId=}")
        return False

    line = hits[0]
    if item_type == 'git':
        pat = re.compile(rf"{item_type}\s+clone")
    elif item_type == 'hg':
        pat = re.compile(rf"{item_type}\s+clone")
    elif item_type == 'svn':
        pat = re.compile(rf"RUN\s+svn\s+(co|checkout)+")
    else:
        WARN(f"No support for {item_type=}, {localId=}")
        return False

    if len(pat.findall(line)) != 1:
        WARN(f"Mismatch the type of component downloading, where {item_type=} for {localId=}")
        return False
    
    if type(commit_date) == type(Path("/tmp")):
        rep_path = commit_date
        """
        Replace the original line with ADD/COPY command
        Then RUN init/update the submodule
        """
        dft.replaceLineat(ct-1,f"ADD {rep_path.name} {src_path}")
        dft.insertLineat(ct,f"RUN bash -cx 'pushd {src_path} ;(git submodule init && git submodule update --force) ;popd'")
        dft.flush()
        return True
    else:
        # Insert Mode
        if item_type == "git":
            repo_dir = parse_git_clone(dft.content.split("\n")[ct-1])
            
            if repo_dir!=None and "/" in repo_dir:
                repo_dir = repo_dir.split("/")[-1]
            if ARVO_Turbo and repo_dir!=None:
                clone_res = clone(item_url,None,dockerfile.parent,repo_dir,commit_date=commit_date)
            else:
                clone_res = False
            if approximate == '-':
                if  clone_res not in [None, False]: # Cache Path
                    dft.replaceLineat(ct-1,f"ADD {repo_dir} {src_path}")
                    dft.insertLineat(ct,f"RUN bash -cx 'pushd {src_path} ; (git reset --hard {item_rev}) || (commit=$(git log --before='{commit_date.isoformat()}' --format='%H' -n1) && git reset --hard $commit || exit 99) ;  (git submodule init && git submodule update --force) ;popd'")
                else:
                    dft.insertLineat(ct,f"RUN bash -cx 'pushd {src_path} ; (git reset --hard {item_rev}) || (commit=$(git log --before='{commit_date.isoformat()}' --format='%H' -n1) && git reset --hard $commit || exit 99) ;  (git submodule init && git submodule update --force) ;popd'")
            else:
                if  clone_res not in [None, False]: # Cache Path
                    dft.replaceLineat(ct-1,f"ADD {repo_dir} {src_path}")
                    dft.insertLineat(ct,f"RUN bash -cx 'pushd {src_path} ; (git reset --hard {item_rev}) || (commit=$(git log --since='{commit_date.isoformat()}' --format='%H' --reverse | head -n1) && git reset --hard $commit || exit 99) ;  (git submodule init && git submodule update --force) ;popd'")
                else:
                    dft.insertLineat(ct,f"RUN bash -cx 'pushd {src_path} ; (git reset --hard {item_rev}) || (commit=$(git log --since='{commit_date.isoformat()}' --format='%H' --reverse | head -n1) && git reset --hard $commit || exit 99) ;  (git submodule init && git submodule update --force) ;popd'")
            dft.flush()
            return True
        elif item_type == 'hg':
            dft.insertLineat(ct,f'''RUN bash -cx "pushd {src_path} ; (hg update --clean -r {item_rev} && hg purge --config extensions.purge=)|| exit 99 ; popd"''')
            dft.flush()
            return True
        elif item_type == "svn":
            dft.replace(pat,f"RUN svn checkout -r {item_rev}")
            dft.flush()
            return True
        else:
            return False

if __name__ == "__main__":
    pass