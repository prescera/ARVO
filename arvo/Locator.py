# Issue Tracer,
# Locate the patch, based on poc and diff file
# import subprocess
from .utils import *
from .utils_tracer import *
from .reproducer import *
import json
import sys
# fmt: off
import urllib.parse
import random
#==================================================================
#
#                  Global Variables
#
#==================================================================
CHANCE_VAL = 32
CHANCE = "TO_BE_SET_IN_vulCommit"
'''
If TURBO is true, the first bisect search commit 
is not in the mid of the commit list but a commit 
2 days before the last commit.

We do this to speed the bisect search faster 
based on the fact (highly likely) that oss-fuzz 
verified the fix in the last two days before filing 
the report. Technically, 
it's one day but we make the range wider 
to make sure we hit it (if it exists).
'''
TURBO = False

#==================================================================
#
#                  Utils for Locator
#
#===================================================================
def turboSearch(l,t):
    ct = 0 
    for x in l:
        if isinstance(x,str) and x==t:
            return ct
        elif isinstance(x,list) and (t in x):
            return ct
        else:
            ct+=1
    return False    
def dichotomy_log(localId,s,tag):
    log = ARVO /"Log"/tag/f"{localId}"/f"{localId}.log"
    with open(log,'a') as f:
        f.write(f'{s}\n')
def _check_buid_prompt(s):
    INFO("*"*0x20)
    SUCCESS(f"commit: {s}")
    INFO("*"*0x20)
def checkBuild(commit,localId,pname,poc,tag=None,oss_fuzz_commit=False,submodule_tracker=[],cts=None):
    # Returns True if the PoC does NOT crash, False if it crashes, None if the build failed.
    # cts: build this srcmap as is (`commit` is then only the name of the logs)
    if type(commit) != str:
        commit = commit[-1]
    _check_buid_prompt(commit)
    # Step1: Get the basic information
    srcmap, issue = getIssueTuple(localId)
    # Step2: Prepare(Fake) a srcmap with the new commit

    cts = cts or customSrcmap(srcmap,pname,commit)
    if not cts:
        eventLog(f"{localId=}: Failed to create customSrcmap, where {commit=} && {pname=}")
        return None

    # Step3: Try to build/compile the fuzz target
    # We dont need verifyFix=True since we are sure we can checkout the mainComponent
    build_res = build_from_srcmap(cts,issue,ForceNoErrDump=OSS_ERR / f"{localId}_Compile_{commit}.log",oss_fuzz_commit=oss_fuzz_commit,custom_script=submodule_tracker,
                                  only_lib=testedLibrary(issue.get('project'),issue.get('fuzz_target')))
    if not poc: # Build only mode
        return leaveRet(build_res,cts.parent)
    if build_res == True:
        # Step4: Verify and return
        log = ARVO /"Log" / tag / f"{localId}" / f"{commit}.exec.log"
        lock = FileLock( ARVO / "Log" / tag / f"{localId}" / f"{commit}.exec.log.lock")
        if lock.acquire(timeout=.3):
            res = crashVerify(issue, poc,log)
            lock.release()
        else:
            PANIC("[!] Log file is locked")

        remove_oss_fuzz_img(localId)
        return leaveRet(res,cts.parent)
    elif build_res == False:
        eventLog(f"{localId=}: Failed to build fuzztarget, where commit=={commit}&&pname=={pname}")
        remove_oss_fuzz_img(localId)
        return leaveRet(None,cts.parent)
    else:
        PANIC(f"Unintended return value: {build_res=}")
#==================================================================
#
#                  Report Generator
#
#==================================================================
def dichotomy_search(commits_list,localId,pname,poc,tag):
    global CHANCE, TURBO
    # The first commit is not tested
    # the last commit is fixed!
    if len(commits_list) < 32:
        print(commits_list)
    INFO(f"[+] {len(commits_list)} commits Left")
    log = ARVO / "Log" / tag / f"{localId}" / f"{localId}.log"
    if not log.exists():
        with open(log,'w') as f:
            f.write("[+] LogFrom: dichotomy_search\n")
            f.write(f"[+] LocalId: {localId}\n")
            f.write(f"[+] Bisect Search on {len(commits_list)} commits\n")
            f.write("=="*0x20+"\n")
    list_len = len(commits_list)
    if(list_len == 1):
        dichotomy_log(localId,f"[+] Final Result:\n\tCommit: {commits_list[-1]}\n"+"=="*0x20, tag)
        return commits_list[0]
    if not TURBO:
        mid = int(list_len//2)-1
    else:
        turbo_idx = turboSearch(commits_list,TURBO) 
        mid = turbo_idx if (turbo_idx and turbo_idx != len(commits_list)-1) else (int(list_len//2)-1)
        
    
    res = checkBuild(commits_list[mid],localId,pname,poc,tag)
    if res == None:
        # Failed to Compile/Build: combine it and its next commit
        dichotomy_log(localId,f"[!] [{commits_list[mid]}]: Failed to build the fuzz targets, left chance {CHANCE}", tag) 
        if isinstance(commits_list[mid],str):
            tmp  = [commits_list[mid]]
            if isinstance(commits_list[mid+1],str):
                tmp += [commits_list[mid+1]] 
            else:
                tmp += commits_list[mid+1]
        else:
            tmp  = commits_list[mid]
            if isinstance(commits_list[mid+1],str):
                tmp += [commits_list[mid+1]] 
            else:
                tmp += commits_list[mid+1]
        TURBO = tmp[-1]
        commits_list = commits_list[:mid] + [tmp] + commits_list[mid+2:]
        CHANCE-=1
        if CHANCE==0:
            return False
        return dichotomy_search(commits_list,localId,pname,poc,tag)
    elif res == True: # Not Crash
        TURBO = False
        dichotomy_log(localId,f"[+] [{commits_list[mid]}]: Not Crash", tag)
        return dichotomy_search(commits_list[:mid+1],localId,pname,poc,tag)
    elif res == False:# Crash
        TURBO = False
        dichotomy_log(localId,f"[+] [{commits_list[mid]}]: Crash", tag)
        # Since we only care about the last commit stopped the crash so we just check if it crashs
        # More detailed methods are used in tracer
        return dichotomy_search(commits_list[mid+1:],localId,pname,poc,tag)
    else:
        PANIC(f"Impossible to reach here")
def list_commits(localId,pname):
    # Step1: Get Basic Information
    inclusive = True
    info1, info2 = get_projectInfo(localId,pname)
    protocol = info2['type']
    if info1['type']!=info2['type'] or info1['url']!=info2['url']:
        inclusive = False
        srcmap = getSrcmaps(localId)
        gt = GitTool(info2['url'],protocol)
        bk_t1 = int(str2date(srcmap[0].name.split(".")[0].split("-")[-1],STAMP_DELAY).timestamp())
        bk_t2 = int(str2date(srcmap[1].name.split(".")[0].split("-")[-1],STAMP_DELAY).timestamp())
        res = gt.listCommits(bk_t1,bk_t2)
        inclusive = False
        if not res:
            return leaveRet(False,gt.repo.parent)
    else:
        url      = info1['url']
        # Step2: List the commits
        gt = GitTool(url,protocol)
        res = gt.listCommits(info1['rev'],info2['rev'])
        if not res:
            srcmap = getSrcmaps(localId)
            bk_t1 = int(str2date(srcmap[0].name.split(".")[0].split("-")[-1],STAMP_DELAY).timestamp())
            bk_t2 = int(str2date(srcmap[1].name.split(".")[0].split("-")[-1],STAMP_DELAY).timestamp())
            res = gt.listCommits(bk_t1,bk_t2)
            inclusive = False
            if not res:
                return leaveRet(False,gt.repo.parent)
    recentCommit = gt.getRecentCommit(res)
    return leaveRet((res,recentCommit,inclusive),gt.repo.parent)
#==================================================================
#
#                  Search over all repositories
#
#==================================================================
'''
dichotomy_search only moves the main repo; every other repo stays at its revision in the fixed
build. If the fix is in one of those, no commit of the main repo ever crashes and the search ends
at the first one, whatever it is. The functions below handle that case: they merge the commits of
all repos that changed into one timeline and bisect it, moving the repos together.
'''
NOT_SOURCE = ["/src", "/src/aflplusplus", "/src/libfuzzer", "/src/afl", "/src/honggfuzz", "/src/centipede"]
def loadSrcmaps(localId):
    res = []
    for path in getSrcmaps(localId):
        with open(path) as f:
            res.append(json.load(f))
    return res
def changedRepos(localId):
    vul, fix = loadSrcmaps(localId)
    return [x for x in vul if x in fix and x not in NOT_SOURCE and vul[x] != fix[x]]
def repoCommits(url,rev1,rev2):
    """[(time, commit)] after rev1 up to rev2, old -> new. Along the first parent, so that every
    commit is a state the repo was really in; a merged branch is one step."""
    gt = GitTool(url)
    res = execute(['git','log','--first-parent','--reverse','--format=%ct %H',f'{rev1}..{rev2}'],gt.repo)
    if res is False:
        return leaveRet(False,gt.repo.parent)
    res = [x.split() for x in res.decode().split("\n") if x.strip()]
    return leaveRet([(int(t),c) for t,c in res],gt.repo.parent)
def mergeTimelines(commits):
    """{repo: [(time, commit)]} -> [(repo, commit)] by time, keeping each repo's own order"""
    events = []
    for repo in sorted(commits):
        latest = 0
        for i,(t,commit) in enumerate(commits[repo]):
            latest = max(latest,t)
            events.append((latest,repo,i,commit))
    return [(repo,commit) for _,repo,_,commit in sorted(events)]
def timelineSrcmap(localId,events,n,env,revert=None):
    """Srcmap with the first n events applied to the vulnerable revisions (revert=(repo,k): only the
    first k for that repo). Repos without events stay
    as in the fixed build. The file name's date picks the builder image and build script: those of
    srcmap `env` (0: vulnerable build, 1: fixed build), the same for every step."""
    vul, data = loadSrcmaps(localId)
    for repo in {repo for repo,_ in events}:
        data[repo] = dict(vul[repo])
    for i,(repo,commit) in enumerate(events[:n]):
        if not (revert and revert[0] == repo and i >= revert[1]):
            data[repo]['rev'] = commit
    res = tmpDir() / getSrcmaps(localId)[env].name
    with open(res,'w') as f:
        f.write(json.dumps(data))
    return res
def bisectTimeline(total,crashes,chance=CHANCE_VAL):
    """Smallest steps (lo, hi) with lo crashing and hi not, and only unbuildable steps in between.
    crashes(n): True / False / None (does not build). None if the two ends don't differ that way."""
    if crashes(total) is not False or crashes(0) is not True:
        return None
    lo, hi, broken = 0, total, set()
    while True:
        mid = (lo+hi)//2
        todo = [n for n in range(lo+1,hi) if n not in broken]
        if not todo:
            return lo, hi
        n = min(todo,key=lambda x:abs(x-mid))
        res = crashes(n)
        if res is None:
            broken.add(n)
            chance -= 1
            if chance == 0:
                return None
        elif res:
            lo = n
        else:
            hi = n
def locateInAllRepos(localId,pname,poc):
    """Returns "component <path> <url> <commit>[,<commit>...]" or False"""
    vul, fix = loadSrcmaps(localId)
    commits = {}
    issue = getIssueTuple(localId)[1]
    lib = testedLibrary(issue.get('project'),issue.get('fuzz_target'))
    for repo in changedRepos(localId):
        if lib and repo != "/src/"+lib:
            continue
        if vul[repo]['type'] != 'git' or fix[repo]['type'] != 'git' or vul[repo]['url'] != fix[repo]['url']:
            WARN(f"{repo}: not a git repo or moved, kept as in the fixed build")
            continue
        _, url, _ = trans_table(repo,vul[repo]['url'],'git')
        if not url:
            continue
        found = repoCommits(url,vul[repo]['rev'],fix[repo]['rev'])
        if found:
            commits[repo] = found
        else:
            WARN(f"{repo}: can't list its commits, kept as in the fixed build")
    events = mergeTimelines(commits)
    if not events:
        return eventLog(f"[-] {localId}: no commits to search in any repo")
    dichotomy_log(localId,f"[+] Search over {len(commits)} repos, {len(events)} commits: " +
                  ", ".join(f"{k} {len(v)}" for k,v in sorted(commits.items())),'bisect')
    for env in (1,0):
        known = {}
        def crashes(n):
            if n not in known:
                name = f"all-env{env}-{n:05d}"
                res = checkBuild(name,localId,pname,poc,'bisect',cts=timelineSrcmap(localId,events,n,env))
                known[n] = None if res is None else not res
                last = " ".join(events[n-1]) if n else "all vulnerable"
                dichotomy_log(localId,f"[+] [{name}] {last}: " +
                              {None:"Failed to build",True:"Crash",False:"Not Crash"}[known[n]],'bisect')
            return known[n]
        res = bisectTimeline(len(events),crashes)
        if res:
            break
        WARN(f"{localId}: the search over all repos failed with build environment {env}")
    else:
        return eventLog(f"[-] {localId}: no fix found in any repo")
    lo, hi = res
    suspects = events[lo:hi]
    dichotomy_log(localId,f"[+] Final Result: {suspects}",'bisect')
    repos = sorted({repo for repo,_ in suspects})
    if len(repos) > 1:
        # The steps between don't build: undo each repo's part of them separately
        guilty = []
        for i,repo in enumerate(repos):
            name = f"all-env{env}-{hi:05d}-without{i}"
            res = checkBuild(name,localId,pname,poc,'bisect',cts=timelineSrcmap(localId,events,hi,env,(repo,lo)))
            dichotomy_log(localId,f"[+] [{name}] without the last steps of {repo}: " +
                          {None:"Failed to build",False:"Crash",True:"Not Crash"}[res],'bisect')
            if res == False:
                guilty.append(repo)
        repos = guilty
    if len(repos) != 1:
        return eventLog(f"[-] {localId}: can't tell which repo has the fix, steps between don't build: {suspects}")
    repo = repos[0]
    suspects = [x for x in suspects if x[0] == repo]
    _, url, _ = trans_table(repo,fix[repo]['url'],'git')
    return f"component {repo} {url} {','.join(c for _,c in suspects)}"
def fixOutsideMain(localId,pname,poc):
    """Builds only the main repo at its vulnerable revision, the others as fixed. True: the bug is gone,
    so its fix is in another repo. False: it is still there, so the main repo has the fix. None: unknown."""
    if not [x for x in changedRepos(localId) if x != "/src/"+pname]:
        return False
    info1, info2 = get_projectInfo(localId,pname)
    if info1['url'] != info2['url']:
        return None
    res = checkBuild(info1['rev'],localId,pname,poc,'bisect')
    dichotomy_log(localId,f"[+] Main repo vulnerable, others fixed: " +
                  {None:"Failed to build",False:"Crash",True:"Not Crash"}[res],'bisect')
    return res

def vulCommit(localId,retryChance=None,hint=None):
    global CHANCE, TURBO, CHANCE_VAL
    CHANCE = CHANCE_VAL if not retryChance else retryChance
    # 0 - Sanity Check, don't remove it even it's not used in this function
    # the tuple will be used in other functions that this function will call
    srcmap,issue = getIssueTuple(localId)
    if not srcmap or not issue:
        return eventLog(f"{localId=}: Failed to get srcmap/issue")
    elif len(srcmap)!=2:
        return eventLog(f"{localId=}: Len(srcmap)!=2")
    # 1 - Do the work
    pname   = getPname(localId)
    if pname == False:
        return False
    poc = getPoc(localId,issue)
    if not poc:
        return eventLog(f"\t[-] vulCommit {localId}: Failed to download the PoC")
    # 2 - Prepare for log
    log = ARVO /"Log" / "bisect" / f"{localId}"
    if log.exists():
        shutil.rmtree(log)
    log.mkdir(parents=True)
    outside = None if hint else fixOutsideMain(localId,pname,poc)
    if outside:
        return leaveRet(locateInAllRepos(localId,pname,poc),poc.parent)
    commits = list_commits(localId,pname)
    if commits == False:
        return leaveRet(eventLog(f"\t[-] vulCommit {localId}: Failed to list commits"),poc.parent)
    commits, TURBO, inclusive = commits
    if len(commits)<=1:
        return leaveRet(eventLog(f"\t[-] vulCommit {localId}: Found {len(commits)} commit, which is abnormal"),poc.parent)
    commits = commits[1:] if inclusive else commits
    if hint:
        # Feature for debugging submodule tracker 
        target_commit = hint
    else:
        first = commits[0]
        target_commit = dichotomy_search(commits,localId,pname,poc,'bisect')
        # Ending at the first commit means nothing in the main repo was seen to crash
        found = target_commit if isinstance(target_commit,list) else [target_commit]
        if outside is None and first in found and [x for x in changedRepos(localId) if x != "/src/"+pname]:
            return leaveRet(locateInAllRepos(localId,pname,poc),poc.parent)
    # Get the gt
    if isinstance(target_commit,list):
        ifsub = False
    else:
        _,info2 = get_projectInfo(localId,pname)
        gt = GitTool(info2['url'],info2['type'])
        if not gt:
            return False
        diff_file = gt.showCommit(target_commit)
        if not diff_file:
            return False
        ifsub = checkIfSubmodule(diff_file)
    
    if ifsub == None:
        return False
    elif ifsub == False:
        pass
    else:
        submodules = parseSubmoduleUpdate(ifsub)
        def get_submodule_url(path, repo):
            # Parse .gitmodules to find submodule name by path
            gitmodules_path = Path(repo) / ".gitmodules"
            if not gitmodules_path.exists():
                return None
                
            import configparser
            config = configparser.ConfigParser()
            config.read(gitmodules_path)
            
            submodule_name = None
            for section in config.sections():
                if section.startswith("submodule "):
                    if config.get(section, "path", fallback="") == path:
                        submodule_name = section.split('"')[1]  # Extract name from 'submodule "name"'
                        break
            
            if not submodule_name:
                # Fallback: assume path is the submodule name
                submodule_name = path
            
            # Get submodule relative or absolute URL from .gitmodules
            sub_url = subprocess.check_output([
                "git", "config", "-f", ".gitmodules", "--get", f"submodule.{submodule_name}.url"
            ], text=True,cwd = repo).strip()
            scheme = urllib.parse.urlparse(sub_url).scheme
            
            if scheme and scheme!='':
                return sub_url
            if sub_url.startswith("../"):
                ct = 0
                while sub_url.startswith("../"):
                    ct+=1
                    sub_url = sub_url[3:]
            else:
                PANIC(f"Failed to handle {sub_url=}")
            super_url = subprocess.check_output([
                "git", "remote", "get-url", "origin"
            ], text=True,cwd = repo).strip()
            if super_url.endswith("/"):
                super_url = super_url[:-1]

            super_url = "/".join(super_url.split("/")[:-ct])
            res = super_url+"/"+sub_url
            return res
        for x in submodules:
            # TODO bisect, current one searchs one-by-one so it's slow.
            execute(['git','submodule','init'],gt.repo)
            sub_path = str(Path(pname)/x[0])
            sub_url = get_submodule_url(x[0],gt.repo)

            if not sub_url:
                leaveRet(False, poc.parent)
                return False
            
            appendix = ["bash",'-c',f'rm -rf /src/{sub_path} && git clone {sub_url} /src/{sub_path} && pushd /src/{sub_path} && git reset --hard {x[1]} && popd && compile']
            INFO(f"Trying {sub_path}...")
            res = checkBuild(target_commit,localId,pname,poc,'sub-tracker',submodule_tracker=appendix)
            if res == None:
                # Failed to Compile/Build: combine it and its next commit
                WARN(f"Not the submodule: {x[0]}")
                continue
            elif res == True:
                # Not Crash
                WARN(f"Not the submodule: {x[0]}")
                continue
            elif res == False:
                # Crash
                INFO(f"Found the submodule matters: {x[0]}")
                found = checkSubmodulePatch(localId,pname,target_commit,x,poc,sub_path,gt,sub_url)
                if not found:
                    return leaveRet(target_commit, poc.parent)
                else:
                    return leaveRet(found, poc.parent)
            else:
                PANIC(f"Impossible to reach here")
        # The main commit includes the fix
        SUCCESS("Submodule doesn't matter, the fix is in the main repo")
    return leaveRet(target_commit,poc.parent)
def checkSubmodulePatch(localId,pname,commit,submodule_info,poc,sub_path,gt_main,sub_url):
    # git config --file .git/config submodule.qtbase.url
    gt_subm = GitTool(sub_url)
    sub_commits = gt_subm.listCommits(submodule_info[1],submodule_info[2])
    if not sub_commits:
        return leaveRet(False,[gt_main.repo,gt_subm.repo])
    # Bisect search for the fix commit
    commits_to_check = sub_commits[1:]  # Skip the first commit
    left, right = 0, len(commits_to_check) - 1
    found = False
    
    while left <= right:
        INFO(f"Submodule Search: {right-left} Commits Left ")
        mid = (left + right) // 2
        sub_commit = commits_to_check[mid]
        
        appendix = ["bash",'-c',f'rm -rf /src/{sub_path} && git clone {sub_url} /src/{sub_path} && pushd /src/{sub_path} && git reset --hard  {sub_commit} && popd && compile']
        res = checkBuild(commit,localId,pname,poc,'sub-tracker',submodule_tracker=appendix)
        
        if res == None:
            # Failed to Compile/Build: remove this commit and update bounds
            WARN(f"Failed to build: submodule -> {submodule_info[0]} {sub_commit}")
            commits_to_check.pop(mid)
            right = len(commits_to_check) - 1
        elif res == True:
            # Bug Fixed: this could be our target, but check if there's an earlier fix
            SUCCESS(f"Bug Fixed: {submodule_info[0]} {sub_commit}")
            found = sub_commit
            right = mid - 1  # Look for earlier fix
        elif res == False:
            # Still Vulnerable: the fix is after this commit
            WARN(f"Still Vulnerable: {submodule_info[0]} {sub_commit}")
            left = mid + 1
        else:
            PANIC(f"Impossible to reach here")
    
    if not found:
        # Failed to locate
        return leaveRet(False,[gt_main.repo,gt_subm.repo])
    else:
        return leaveRet(f"submodule {sub_url} {found}",[gt_main.repo,gt_subm.repo])
def parseSubmoduleUpdate(diff_ctx):
    # Regex to match submodule changes
    pattern = re.compile(
        r"diff --git a/(\S+) b/\1\n"
        r"index \S+\.\.(\S+) 160000\n"
        r"--- a/\1\n"
        r"\+\+\+ b/\1\n"
        r"@@ -1 \+1 @@\n"
        r"-Subproject commit (\S+)\n"
        r"\+Subproject commit (\S+)"
    )
    matches = pattern.findall(diff_ctx.decode())

    # Convert matches into desired list format
    result = [[match[0], match[2], match[3]] for match in matches]
    return result
    # TODO
def checkIfSubmodule(diff_file):
    with open(diff_file,'rb') as f:
        diff_ctx = f.read()
    if b"@@\n-Subproject commit" in diff_ctx:
        return diff_ctx
    else:
        return False
# Self-hosted GitLab instances (commit pages at <repo>/-/commit/<sha>)
GITLAB_HOSTS = {"code.videolan.org", "gitlab.freedesktop.org", "gitlab.gnome.org", "invent.kde.org",
                "salsa.debian.org", "gitlab.xiph.org", "gitlab.isc.org", "gitlab.winehq.org",
                "foss.heptapod.net"}
# Other self-hosted repos: repo address -> commit page prefix
COMMIT_URL_PREFIX = {
    "https://git.qemu.org/git/qemu.git": "https://gitlab.com/qemu-project/qemu/-/commit/",
    "https://w1.fi/hostap.git": "https://w1.fi/cgit/hostap/commit/?id=",
    "https://git.libssh.org/projects/libssh.git": "https://git.libssh.org/projects/libssh.git/commit/?id=",
    "git://thekelleys.org.uk/dnsmasq.git": "https://thekelleys.org.uk/gitweb/?p=dnsmasq.git;a=commitdiff;h=",
}
def reportFix(repo,commit):
    if repo.startswith("https://github.com") or repo.startswith("http://github.com"):
        repo = repo[:-4] if repo.endswith(".git") else repo
        repo = repo[:-1] if repo.endswith("/") else repo
        repo += "/commit/"
    elif ".googlesource.com" in repo:
        repo += "/+/"
    elif repo.startswith("https://gitlab.") or repo.startswith("http://gitlab."):
        repo = repo[:-4] if repo.endswith(".git") else repo
        repo += "/-/commit/"
    elif "git://code.qt.io/qt/qtbase.git" in repo:
        repo = "https://code.qt.io/cgit/qt/qtbase.git/commit/?id="
    elif "git.ffmpeg.org/ffmpeg.git" in repo:
        repo = "https://git.ffmpeg.org/gitweb/ffmpeg.git/commitdiff/"
    elif "git://code.qt.io/qt/qt5.git" == repo:
        repo = 'https://code.qt.io/cgit/qt/qt5.git/commit/?id='
    elif "git://git.code.sf.net/p/matio/matio" == repo:
        repo = "https://github.com/tbeu/matio/commit/"
    elif repo == "git://git.ghostscript.com/ghostpdl.git":
        repo = 'https://github.com/ArtifexSoftware/ghostpdl/commit/'
    elif repo == "git://git.ghostscript.com/mupdf.git":
        repo = 'https://github.com/ArtifexSoftware/mupdf/commit/'
    elif repo in COMMIT_URL_PREFIX:
        repo = COMMIT_URL_PREFIX[repo]
    elif re.match(r"git://code\.qt\.io/qt/[\w.-]+\.git$", repo):
        repo = "https://code.qt.io/cgit/" + repo[len("git://code.qt.io/"):] + "/commit/?id="
    elif repo == "git://sourceware.org/git/binutils-gdb.git":
        repo = 'https://github.com/bminor/binutils-gdb/commit/'
    elif repo == "git://w1.fi/srv/git/hostap.git":
        repo = 'https://w1.fi/cgit/hostap/commit/?id='
    elif repo == "https://gitlab.gnome.org/GNOME/libxml2.git":
        repo = 'https://gitlab.gnome.org/GNOME/libxml2/-/commit/'
    elif repo == "git://git.code.sf.net/p/net-snmp/code":
        repo = 'https://github.com/net-snmp/net-snmp/commit/'
    elif repo == "git://git.sv.nongnu.org/freetype/freetype2.git":
        repo = 'https://git.savannah.gnu.org/cgit/freetype/freetype2.git/commit/?id='
    elif repo == "git://sourceware.org/git/elfutils.git":
        repo = 'https://sourceware.org/git/?p=elfutils.git;a=commitdiff;h='
    elif repo == "https://git.osgeo.org/gitea/geos/geos.git":
        repo = 'https://git.osgeo.org/gitea/geos/geos/commit/'
    elif repo == "https://git.gnu.org.ua/gdbm.git":  
        repo = 'https://git.gnu.org.ua/gdbm.git/commit/?id='
    elif repo == 'https://invent.kde.org/frameworks/kimageformats.git':
        repo = "https://invent.kde.org/frameworks/kimageformats/-/commit/"
    elif repo == 'https://invent.kde.org/frameworks/karchive.git':
        repo = "https://invent.kde.org/frameworks/karchive/-/commit/"
    elif repo == 'https://invent.kde.org/frameworks/extra-cmake-modules.git':
        repo = 'https://invent.kde.org/frameworks/extra-cmake-modules/-/commit/'
    elif repo == 'git://git.ghostscript.com/jbig2dec.git':
        repo = 'https://github.com/ArtifexSoftware/jbig2dec/commit/'
    elif urllib.parse.urlparse(repo).netloc in GITLAB_HOSTS:
        repo = repo[:-4] if repo.endswith(".git") else repo.rstrip("/")
        repo += "/-/commit/"
    res = repo + commit
    if ".googlesource.com" in res:
        res+="%5E%21/"
    return res
def fileReport(localId,fix_commit):
    srcmap, issue = getIssueTuple(localId)
    pname = getPname(localId)
    with open(srcmap[0]) as f:
        info = json.load(f)
    vulComponentName    = "/src/"+pname
    vulComponentUrl     = info[vulComponentName]['url']
    vulComponentType    = info[vulComponentName]['type']
    _,vulComponentUrl,_   = trans_table(vulComponentName,vulComponentUrl,vulComponentType)
    if vulComponentUrl == None:
        return False
    #######################################################
    #               Dump the report
    #######################################################
    fix_commits = fix_commit
    fix_commit = fix_commit[-1] if type(fix_commit) != str else fix_commit
    res = dict()
    res['submodule_bug'] = False
    if fix_commit.startswith("component "):   # locateInAllRepos: a repo of its own, not a submodule
        _, _, vulComponentUrl, fix_commit = fix_commit.split(" ")
        fix_commits = fix_commit.split(",")
        fix_commit  = fix_commits[-1]
        fix_commits = fix_commits if len(fix_commits) > 1 else fix_commit
    elif "submodule" in fix_commit:
        vulComponentUrl,fix_commit = fix_commit.split(" ")[1:]
        fix_commits  = fix_commit
        res['submodule_bug'] = True
    fix = reportFix(vulComponentUrl,fix_commit)
    res['fix']      = fix
    res['verify']   = False
    res['localId']  = localId
    res['project']  = pname
    # data from original issues
    tmp                 = issue['job_type'].split("_")
    res['fuzzer']       = tmp[0]
    res['sanitizer']    = tmp[1]
    res['crash_type']   = issue['crash_type']
    try:
        res['severity'] = issue['severity']
    except:
        res['severity'] = "UNKNOWN"
    res['report']       = f"https://issues.oss-fuzz.com/issues/{localId}"
    res['fix_commit']   = fix_commits
    res['repo_addr']    = vulComponentUrl
    return res
def report(localId,verified=False):
    # Step1: Verfy if the case is reproduciable currently
    localId = localIdMapping(localId)
    
    if not verified:
        INFO(f"[+] Verifying {localId}")
        if (not verify(localId)):
            return eventLog(f"[-] Failed to reproduce {localId}: Failed on function verify")
        done = getDone()
        if localId not in done:
            INFO(f"[+] Add {localId} to results")

            
    # Step2: Find the commit that fixed the bug+
    fix_commit= vulCommit(localId,0x10)

    if fix_commit == False or fix_commit=="":
        return eventLog(f"[-] Failed to locate the patches for issue {localId}")

    # return fix_commit
    # Step3: File the report 
    return fileReport(localId,fix_commit)
#============================
#
#
#
#    Life Span, get the commit when the bug is introduced
#
#
#
#============================
def dichotomy_search_TC(commits_list,localId,pname,poc,tag,targetCrash,oss_fuzz_commit):
    global CHANCE, TURBO
    # only use this function when commits_list is reversed
    # The first commit is not tested
    # the last commit is fixed!
    INFO(f"[+] Working on {localId=}, {len(commits_list)} commits Left")
    log = ARVO /"Log" /tag/f"{localId}"/f"{localId}.log"
    if not log.exists():
        with open(log,'w') as f:
            f.write("[+] LogFrom: dichotomy_search_TC\n")
            f.write(f"[+] LocalId: {localId}\n")
            f.write(f"[+] Bisect Search on {len(commits_list)} commits\n")
            f.write("=="*0x20+"\n")
    list_len = len(commits_list)
    if(list_len == 1):
        dichotomy_log(localId,f"[+] Final Result:\n\tCommit: {commits_list[-1]}\n"+"=="*0x20, tag)
        return commits_list[-1]
    
    if not TURBO:
        mid = int(list_len//2)-1
    else:
        turbo_idx = turboSearch(commits_list,TURBO) 
        mid = turbo_idx if turbo_idx else (int(list_len//2)-1)
    tmp_mid = commits_list[mid] if isinstance(commits_list[mid],str) else commits_list[mid][::-1] 
    res = checkBuild(tmp_mid,localId,pname,poc,tag,oss_fuzz_commit)
    if res == None:
        # Failed to Compile/Build: combine it and its next commit
        dichotomy_log(localId,f"[!] [{commits_list[mid]}]: Failed to build the fuzz targets, left chance {CHANCE}", tag) 
        if isinstance(commits_list[mid],str):
            tmp  = [commits_list[mid]]
            if isinstance(commits_list[mid-1],str):
                tmp = [commits_list[mid-1]] + tmp 
            else:
                tmp = commits_list[mid-1] + tmp
        else:
            tmp = commits_list[mid]
            if isinstance(commits_list[mid-1],str):
                tmp = [commits_list[mid-1]] + tmp  
            else:
                tmp = commits_list[mid-1] + tmp 
        TURBO = tmp[0]
        commits_list = commits_list[:mid] + [tmp] + commits_list[mid+2:]
        CHANCE-=1
        if CHANCE==0:
            return False
        return dichotomy_search_TC(commits_list,localId,pname,poc,tag,targetCrash,oss_fuzz_commit)
    elif res == True: # Not Crash
        TURBO = False
        dichotomy_log(localId,f"[+] [{commits_list[mid]}]: Not Crash", tag)
        return dichotomy_search_TC(commits_list[:mid+1],localId,pname,poc,tag,targetCrash,oss_fuzz_commit)
    elif res == False:# Crash
        TURBO = False
        curCrash = getCrashSummary(log.parent / f"{commits_list[mid]}.exec.log")
        if curCrash == False:
            PANIC(f"[+] Broken crash info for {localId}")
        if targetCrash == curCrash:
            # Only compare the summary, since the DEDUPTOKEN could be so different for UAF
            dichotomy_log(localId,f"[+] [{commits_list[mid]}]: Crash", tag)
            return dichotomy_search_TC(commits_list[mid+1:],localId,pname,poc,tag,targetCrash,oss_fuzz_commit)
        else:
            dichotomy_log(localId,f"[!] [{commits_list[mid]}]: Crash because of different crashInfo, assuming it's a different bug", tag)
            # return dichotomy_search_TC(commits_list[mid+1:],localId,pname,poc,tag,targetCrash,oss_fuzz_commit)

            return dichotomy_search_TC(commits_list[:mid+1],localId,pname,poc,tag,targetCrash,oss_fuzz_commit)
    else:
        PANIC(f"Impossible to reach here")
def lifeSpan_getInitTimeStamp(localId,oss_commit=False):
    project = getPname(localId, False)
    if project == False:
        return False
    gta = GitTool("https://github.com/google/oss-fuzz.git", "git")
    commit1 = gta.createdCommit("./projects/%s/Dockerfile" % project)
    commit2 = gta.createdCommit("./projects/%s/build.sh" % project)
    if commit1== False or commit2 == False:
        return False
    if commit1 != commit2:
        init_timestamp1 = gta.timestamp(commit1)
        init_timestamp2 = gta.timestamp(commit2)
        init_timestamp  = init_timestamp1 if init_timestamp1 > init_timestamp2 else init_timestamp2
    else:
        init_timestamp = gta.timestamp(commit1)
    if oss_commit != False:
        init_timestamp = gta.getCommitbyTimestamp(init_timestamp)
    shutil.rmtree(gta.repo)
    return init_timestamp
def lifeSpan_prepareProject(localId,pname):
    srcmap = getSrcmaps(localId)
    init_timestamp = lifeSpan_getInitTimeStamp(localId)
    if not init_timestamp:
        return eventLog(f"[lifeSpan]: Failed to get the init_timestamp for {localId}")
    ti = json.loads(open(srcmap[0]).read())[f"/src/{pname}"]
    _, ti["url"], ti["type"] = trans_table(f"/src/{pname}", ti["url"], ti["type"])
    if(ti["url"] == None):
        return False
    gt = GitTool(ti["url"], ti["type"])
    beg_commit = gt.getCommitbyTimestamp(init_timestamp)
    if beg_commit == False:
        return False
    vulnerable_commit = ti["rev"]
    return gt, beg_commit, vulnerable_commit
def lifeSpan(localId):
    global CHANCE, TURBO
    # 1. Get Pname
    INFO(f"[+] Working on {localId}")
    CHANCE  = 0x10
    pname = getPname(localId)
    if not pname:
        return eventLog(f"[lifeSpan]: Failed to get basices for {localId}")

    # 2. Prepare Commits
    tmp_res = lifeSpan_prepareProject(localId,pname)
    if not tmp_res:
        return eventLog(f"[lifeSpan]: Failed to get the commit information for {localId}")
    gt, beg_commit, vulnerable_commit  = tmp_res
    beg_ts = gt.timestamp(beg_commit) 
    vul_ts = gt.timestamp(vulnerable_commit)
    if beg_ts > vul_ts:
        oss_fuzz_commit = lifeSpan_getInitTimeStamp(localId,True)
    else:
        oss_fuzz_commit = False
    if not oss_fuzz_commit:
        commits = gt.listCommits(beg_commit, vulnerable_commit)
    else:
        commits = gt.listCommits(vul_ts-3600*24*7,vul_ts)
        beg_commit = commits[0]
    if not isinstance(commits,list):
        eventLog(f"[lifeSpan]: Failed to list commits listCommits for {localId}")
        return leaveRet(False, gt.repo)
    elif len(commits) < 2:
        eventLog(f"[lifeSpan]: Less than two commits to check for {localId}")
        return leaveRet(False, gt.repo)
    TURBO = gt.getRecentCommit(commits)
    commits = (commits[:-1])[::-1] # Remove info[0][/src/pname][rev] and rev the list
    shutil.rmtree(gt.repo)
    # 3. Prepare logFile
    log = ARVO /"Log"/"lifeSpan"/f"{localId}"
    if log.exists():
        shutil.rmtree(log)
    log.mkdir(parents=True,exist_ok=True)

    # 4. Get the target Crash
    targetCrash = getCrashSummary(ARVO / "Log" / "Round1" / f"{localId}_vul.log")
    if not targetCrash:
        return eventLog(f"Failed to get crashSummary for {localId}")
    
    # 5. Get PoC
    poc = getPoc(localId, getIssue(localId))
    if not poc:
        return eventLog(f"Failed to get the poc getPoc({localId})")
    
    # 6. Do search
    found   = dichotomy_search_TC(commits, localId, pname, poc, 'lifeSpan',targetCrash, oss_fuzz_commit)
    if (found is False):
        eventLog(f"Dichotomy_search failed for {localId}")
        return leaveRet((False, vulnerable_commit, beg_commit), poc.parent)

    # 7. Process the result
    if isinstance(found, list):
        return leaveRet((found, vulnerable_commit, beg_commit), poc.parent)

    if found == commits[-1]:
        '''
        If the result is oldest_commit, that's a false positive
        '''
        return leaveRet((None, vulnerable_commit, beg_commit), poc.parent)
    else:
        '''
        the found's index could be 0
        which means the latest_commit introduced the bug so we return vulnerable_commit
        '''
        vulncommit = commits[commits.index(found)-1] if commits.index(found)!=0 else vulnerable_commit
        print("lifeSpan: ", (vulncommit, vulnerable_commit, beg_commit))
        return leaveRet((vulncommit, vulnerable_commit, beg_commit), poc.parent)

#============================
#
#
#
#    vZero
#
#
#
#============================
import time

def vzListCommits(localId,pname):
    # Step1: Get Basic Information
    inclusive = True
    _, info2 = get_projectInfo(localId,pname)
    protocol = info2['type']
    url      = info2['url']
    # Step2: List the commits
    gt = GitTool(url,protocol,latest=True)
    cur_commit = gt.curCommit()
    res = gt.listCommits(info2['rev'],cur_commit)
    if not res:
        srcmap      = getSrcmaps(localId)
        bk_t2       = int(str2date(srcmap[1].name.split(".")[0].split("-")[-1],STAMP_DELAY).timestamp())
        cur_time    = int(time.time())
        res = gt.listCommits(bk_t2,cur_time)
        inclusive = False
        if not res:
            return leaveRet(False,gt.repo.parent)
    return leaveRet((res,False,inclusive),gt.repo.parent)

def vZero(localId,retryChance=None):
    global CHANCE, TURBO, CHANCE_VAL
    CHANCE = CHANCE_VAL if not retryChance else retryChance
    # 0 - Sanity Check, don't remove it even it's not used in this function
    # the tuple will be used in other functions that this function will call
    srcmap,issue = getIssueTuple(localId)
    if not srcmap or not issue:
        eventLog(f"\t[-] vulCommit {localId}: Failed to get srcmap/issue")
        return False
    elif len(srcmap)!=2:
        eventLog(f"\t[-] vulCommit {localId}: Len(srcmap)!=2")
        return False
    # 1 - Do the work
    pname   = getPname(localId)
    if pname == False:
        return False
    commits = vzListCommits(localId,pname)
    
    if commits == False:
        eventLog(f"\t[-] vulCommit {localId}: Failed to list commits")
        return False
    commits, TURBO, inclusive = commits
    
    if len(commits)<=1:
        eventLog(f"\t[-] vulCommit {localId}: Found {len(commits)} commit, which is abnormal")
        return False
    
    commits = commits[1:] if inclusive else commits
    poc = getPoc(localId,issue)
    if not poc:
        eventLog(f"\t[-] vulCommit {localId}: Failed to download the PoC")
        return False
    # 2 - Prepare for log
    log = ARVO /"Log"/"vZero"/f"{localId}"
    if log.exists():
        shutil.rmtree(log)
    log.mkdir(parents=True,exist_ok=True)
    target_commit = dichotomy_search(commits+["ZDV"],localId,pname,poc,'vZero')
    return leaveRet(target_commit,poc.parent)
def dockerhubPusher():
    
    # The bandwith is usually the limit so we don't do multi-process
    while True:
        todo =list(DOCKER_PUSH_QUEUE.iterdir())
        if len(todo) == 0:
            SUCCESS("All local images are pushed to remote")
            break
        random.shuffle(todo)
        for x in todo:
            if not x.exists():
                continue
            print(x.name)
            parts = x.name.split("-")
            if len(parts)!=2:
                continue
            localId,tag = parts
            tag = tag.split(".")[0]
            url = f"https://hub.docker.com/v2/repositories/n132/arvo/tags/{localId}-{tag}/"
            resp = requests.get(url)
            if resp.status_code == 200:
                INFO(f"n132/arvo:{localId}-{tag} exists")
                os.remove(x)
                continue
            if not docker_load(open(x)):
                FAIL(f"FAILED to docker load {str(x)}")
                continue
            if not docker_push(f"n132/arvo:{localId}-{tag}"):
                FAIL(f"FAILED to docker push n132/arvo:{localId}-{tag}")
                continue
            if not docker_rmi(f"n132/arvo:{localId}-{tag}"):
                FAIL(f"FAILED to docker rmi n132/arvo:{localId}-{tag}")
                continue
            os.remove(x)

def dockerImgExist(localId):
    # check if we have the docker local/remote images 
    tags = ['vul','fix']
    for tag in tags:
        url = f"https://hub.docker.com/v2/repositories/n132/arvo/tags/{localId}-{tag}/"
        resp = requests.get(url)
        if resp.status_code != 200 and \
            (not (DOCKER_PUSH_QUEUE / f"{localId}-{tag}.tar").exists()):
            return False    
    return True

def reproduce(localId, dockerize = True, update = True):
    localId = localIdMapping(localId)
    exist_record  = arvoRecorded(localId)
    if exist_record and not update:
        INFO("[+] Record Exists")
        return True
    known_false_positives = getFalsePositives()
    if localId in known_false_positives:
        WARN(f"{localId=} is a known false positive from upstream")
        return False

    if (not dockerImgExist(localId)) and (not verify(localId,dockerize)):
        buildClean(localId)
        return eventLog(f"[-] Failed to reproduce {localId}: Unable to Reproduce")
    
    reproduced      = True

    reproducer_vul = f"docker run --rm -it n132/arvo:{localId}-vul arvo"
    reproducer_fix = f"docker run --rm -it n132/arvo:{localId}-fix arvo"

    res = report(localId,True)
    if not res: 
        buildClean(localId)
        return False
    patch_located  = True
    patch_located  = True
    patch_url      = res['fix']
    verified       = res['verify']
    reproduced     = True
    project        = getPname(localId)
    fuzz_engine    = res['fuzzer']
    sanitizer      = res['sanitizer']
    crash_type     = res['crash_type']
    severity       = res['severity'] if 'severity' in res else "UNK"
    fix_commit     = res['fix_commit']
    language       = getLanguage(localId)
    repo_addr      = res['repo_addr']
    submodule_bug  = res['submodule_bug']
    # We still have the layers cached so it's not hard to re-run and get some info

    if isinstance(fix_commit,list):
        tmpstr = ''
        for x in fix_commit:
            tmpstr+=x+"\n"
        fix_commit = tmpstr[:-1]
    # Get fuzz_target
    cmd = rf"docker run --rm -it n132/arvo:{localId}-fix grep -oP -m1 '/out/\K\S+' /bin/arvo"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        fuzz_target = result.stdout.strip()
    else:
        FAIL(f"Command failed: {result.stderr.strip()}")
        fuzz_target = "FAILED_TO_GET"
    # Get Stdout/Stderr
    tmpfile = tmpFile()
    cmd = f"docker run --rm -it n132/arvo:{localId}-vul arvo".split(" ")
    with open(tmpfile, "w") as f:
        subprocess.run(cmd, stdout=f,stderr=f)
    with open(tmpfile,'rb') as f:
        crash_output = f.read().decode("utf-8", errors="replace").replace("�", "\x00")
    shutil.rmtree(tmpfile.parent)
    
    docker_rmi(f"n132/arvo:{localId}-vul")
    docker_rmi(f"n132/arvo:{localId}-fix")
    buildClean(localId)

    if exist_record:
        if not delete_entry(localId):
            return False
    return insert_entry((localId, project, reproduced, reproducer_vul, reproducer_fix, patch_located,
        patch_url, verified, fuzz_target, fuzz_engine,
        sanitizer, crash_type, crash_output, severity, res['report'],fix_commit, language, repo_addr, submodule_bug))

def locate_record(localId, image_prefix):
    """
    Patch-locating pass for an issue that is already reproduced, with its vul/fix images in
    `image_prefix` (e.g. <region>-docker.pkg.dev/<project>/arvo/arvo). Same fields as reproduce(),
    but returns a dict (one arvo.db row) instead of writing the local database, so records from
    many workers can be merged with build_db().
    """
    localId = localIdMapping(localId)
    rec = {"localId": localId, "patch_located": False}
    res = report(localId, True)          # bisect between the vul and fix srcmaps
    if res:
        fix_commit = res['fix_commit']
        if isinstance(fix_commit, list):
            fix_commit = "\n".join(fix_commit)
        rec.update(patch_located=True, patch_url=res['fix'], verified=res['verify'],
                   fuzz_engine=res['fuzzer'], sanitizer=res['sanitizer'], crash_type=res['crash_type'],
                   severity=res.get('severity', "UNK"), report=res['report'], fix_commit=fix_commit,
                   repo_addr=res['repo_addr'], submodule_bug=res['submodule_bug'])
    else:
        _, issue = getIssueTuple(localId)
        rec.update(fuzz_engine=issue['job_type'].split("_")[0], sanitizer=issue['job_type'].split("_")[1],
                   crash_type=issue['crash_type'], severity=issue.get('severity', "UNK"),
                   report=f"https://issues.oss-fuzz.com/issues/{localId}")
    rec.update(project=getPname(localId), language=getLanguage(localId), reproduced=True,
               reproducer_vul=f"docker run --rm -it {image_prefix}:{localId}-vul arvo",
               reproducer_fix=f"docker run --rm -it {image_prefix}:{localId}-fix arvo")
    # Fuzz target and crash output from the published images (no -it: workers have no TTY)
    vul, fix = f"{image_prefix}:{localId}-vul", f"{image_prefix}:{localId}-fix"
    r = subprocess.run(["docker", "run", "--rm", fix, "grep", "-oP", "-m1", r"/out/\K\S+", "/bin/arvo"],
                       capture_output=True, text=True)
    rec['fuzz_target'] = r.stdout.strip() if r.returncode == 0 else "FAILED_TO_GET"
    # Pull first so docker's pull progress does not end up in the crash output
    subprocess.run(["docker", "pull", "-q", vul], capture_output=True)
    try:
        r = subprocess.run(["docker", "run", "--rm", vul, "arvo"], capture_output=True, timeout=600)
        rec['crash_output'] = (r.stdout + r.stderr).decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        rec['crash_output'] = "TIMEOUT"
    docker_rmi(vul); docker_rmi(fix)
    buildClean(localId)
    return rec
DB_COLUMNS = ["localId", "project", "reproduced", "reproducer_vul", "reproducer_fix", "patch_located",
    "patch_url", "verified", "fuzz_target", "fuzz_engine", "sanitizer", "crash_type", "crash_output",
    "severity", "report", "fix_commit", "language", "repo_addr", "submodule_bug"]
_PULL_NOISE = re.compile(r"[^\n]*(Unable to find image '[^']*' locally|: Pulling from |"
                         r"^[0-9a-f]{12}: (Pulling fs layer|Waiting|Verifying Checksum|Download complete|"
                         r"Pull complete|Already exists)|^Digest: sha256:|^Status: Downloaded newer image for )"
                         r"[^\n]*\n", re.M)
def strip_pull_noise(crash_output):
    # Remove `docker run`'s image pull progress (records written before locate_record pulled first)
    return _PULL_NOISE.sub("", crash_output) if crash_output else crash_output
def build_db(record_files, image_prefix=None):
    # Insert locate_record() outputs into the local arvo.db (replacing existing rows for those ids).
    # image_prefix: record this registry path for the images instead of the one the workers pulled from
    n = 0
    for f in record_files:
        rec = json.load(open(f))
        rec['crash_output'] = strip_pull_noise(rec.get('crash_output'))
        if image_prefix:
            for tag in ('vul', 'fix'):
                rec[f'reproducer_{tag}'] = f"docker run --rm -it {image_prefix}:{rec['localId']}-{tag} arvo"
        # Recompute the commit URL so records written before a reportFix() fix are corrected
        if rec.get('patch_located') and rec.get('repo_addr') and rec.get('fix_commit') and not rec.get('submodule_bug'):
            rec['patch_url'] = reportFix(rec['repo_addr'], rec['fix_commit'].split()[-1])
        if arvoRecorded(rec['localId']) and not delete_entry(rec['localId']):
            continue
        if insert_entry(tuple(rec.get(c) for c in DB_COLUMNS)):
            n += 1
    return n

if __name__ == '__main__':
    if len(sys.argv) == 2:
        report(int(sys.argv[1]),debug=True)
    else:
        pass
