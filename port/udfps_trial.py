import hashlib
import os
import pathlib
import shlex
import subprocess
import sys
import time

adb = shlex.split(os.environ.get('ADB', 'adb'))
if os.environ.get('ANDROID_SERIAL'):
    adb += ['-s', os.environ['ANDROID_SERIAL']]
local = pathlib.Path(os.environ.get('CORVETTE_UDFPS_TRIAL_DIR', 'out/udfps-trial'))
tmp = '/dev/corvette-udfps'
ui_target = '/system_ext/priv-app/SystemUI/SystemUI.apk'
ui_old = '/dev/corvette-ui/SystemUI.apk'
composer_target = '/vendor/bin/hw/vendor.qti.hardware.display.composer-service'
files = {
    composer_target: (
        'vendor.qti.hardware.display.composer-service',
        'a352f3bf4dca42895849241764b18def52dc0d75aff5e8afae0e13c30780d6d0',
        '0:2000', '755', 'u:object_r:hal_graphics_composer_default_exec:s0'),
    '/vendor/lib64/libsdedrm.so': (
        'libsdedrm.so',
        '786035e5e8509133323c49f363cf6c0bacc45857ce4cd4c79d3a19ae783b8f32',
        '0:0', '644', 'u:object_r:vendor_file:s0'),
    '/vendor/lib64/libsdmdal.so': (
        'libsdmdal.so',
        '465074082201922243e2e2b3ab11c54f66672746b4a95dd2bfa870dd756eb962',
        '0:0', '644', 'u:object_r:vendor_file:s0'),
    '/vendor/lib64/libsdmcore.so': (
        'libsdmcore.so',
        '481a34980d5f47f9fe9a3a4a1287307eb8fa3c66681b6cb341be104fbde601b8',
        '0:0', '644', 'u:object_r:vendor_file:s0'),
    ui_target: (
        'SystemUI.apk',
        '7d931df83de18322bf57e8a2850a1fe0e16f93a44e6f1f473863942e6b922cf6',
        '0:0', '644', 'u:object_r:system_file:s0'),
}
old_hashes = {
    composer_target: '312afe31e112cbe565705571fbdd44cc5aaf569929dbd09c56c0341ec84d7107',
    '/vendor/lib64/libsdedrm.so': '4e92f90698aea54b3fb086716841e84af9ec4fd82ab928c7c11aa364c9713dee',
    '/vendor/lib64/libsdmdal.so': '50f153c0f07d97b90805e52ad77395db4bd598409f7ae8a3c87d51cf3fe639ca',
    '/vendor/lib64/libsdmcore.so': '354dc6297ea70cf53ded1ed6d8dcf56e2fa9fb52888fb319ed152203ed79e855',
    ui_target: '04117e68aa34251159175692e8050e50515ce6a2e6451c2676b1eb966e24886a',
}


def run(*args, timeout=30):
    p = subprocess.run(adb + list(args), capture_output=True, timeout=timeout)
    out = (p.stdout + p.stderr).decode(errors='replace').strip()
    if p.returncode:
        raise RuntimeError(f'adb {args[0]} failed ({p.returncode}): {out[-400:]}')
    return out


def sh(cmd, timeout=30):
    return run('shell', cmd, timeout=timeout)


def exists(path):
    return sh('if test -e ' + path + '; then echo yes; fi') == 'yes'


def sha(path):
    return sh('sha256sum ' + path).split()[0]


def inode(path):
    return sh('stat -c %i ' + path)


def mountinfo():
    return sh('cat /proc/self/mountinfo').splitlines()


def is_mounted(path):
    return any(len(line.split()) > 4 and line.split()[4] == path for line in mountinfo())


def pid(name):
    value = sh('pidof ' + name).split()
    return value[0] if value else ''


def composer_pid():
    return sh('pidof vendor.qti.hardware.display.composer-service || true').strip()


def verify_loaded(pid_value, targets, timeout=10):
    end = time.monotonic() + timeout
    while True:
        try:
            maps = sh('cat /proc/' + pid_value + '/maps')
            ok = True
            for target in targets:
                ino = inode(tmp + '/' + files[target][0])
                if not any(line.endswith(target) and len(line.split()) > 4
                           and line.split()[4] == ino for line in maps.splitlines()):
                    ok = False
            if ok:
                return
        except Exception:
            ok = False
        if not ok and time.monotonic() < end:
            time.sleep(.3)
            continue
        raise RuntimeError(f'Expected files are not mapped in PID {pid_value}: {targets}')


def stage():
    sh('mkdir -m 700 ' + tmp)
    sh('mount -t tmpfs -o mode=700,size=96m,suid tmpfs ' + tmp)
    line = [l for l in mountinfo() if l.split()[4] == tmp][0]
    if 'nosuid' in line.split()[5].split(','):
        raise RuntimeError('Staging tmpfs unexpectedly has nosuid')
    print('staging tmpfs mounted without nosuid')
    for target, (name, expected, owner, mode, label) in files.items():
        data = (local / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError('Local hash mismatch: ' + name)
        src = tmp + '/' + name
        run('push', str(local / name), src)
        sh(f'chown {owner} {src}')
        sh(f'chmod {mode} {src}')
        sh(f'chcon {label} {src}')
        got_label = sh('ls -Z ' + src).split()[0]
        if got_label != label:
            raise RuntimeError('SELinux label mismatch: ' + name)
        if sha(src) != expected:
            raise RuntimeError('Device hash mismatch: ' + name)
        print('staged', name, expected[:16], label)


def restore(mounted):
    for target in reversed(mounted):
        try:
            sh('umount -l ' + target)
            print('unmounted', target)
        except Exception as e:
            print('unmount warning', target, str(e)[:160])
    if ui_target in mounted:
        try:
            sh('mount -o bind ' + ui_old + ' ' + ui_target)
            print('restored temporary SystemUI v1')
        except Exception as e:
            print('UI restore warning', str(e)[:160])
    if any(t.startswith('/vendor/') for t in mounted):
        try:
            restart_composer()
        except Exception as e:
            print('display restart warning', str(e)[:200])
            return
        try:
            wait_framework(0)
        except Exception as e:
            print('framework wait warning', str(e)[:200])
    try:
        if exists(tmp):
            if is_mounted(tmp):
                sh('umount -l ' + tmp)
            sh('rm -f ' + tmp + '/* || true')
            sh('rmdir ' + tmp + ' || true')
    except Exception as e:
        print('staging cleanup warning', str(e)[:160])


def restart_composer():
    old = composer_pid()
    print('old composer PID', old)
    sh('setprop ctl.restart vendor.qti.hardware.display.composer')
    end = time.monotonic() + 45
    while time.monotonic() < end:
        try:
            current = composer_pid()
            if current and current != old and all(c.isdigit() for c in current.split()):
                new = current.split()[-1]
                print('new composer PID', new)
                return new
        except Exception:
            pass
        time.sleep(.3)
    raise RuntimeError('Display composer process did not restart')


def wait_framework(old_ui, timeout=100):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            ui = pid('com.android.systemui')
            server = pid('system_server')
            if ui.isdigit() and ui != old_ui and server.isdigit() and \
                    sh('getprop sys.boot_completed') == '1':
                focus = sh('dumpsys window | grep -m1 mCurrentFocus')
                if 'mCurrentFocus=' in focus:
                    return ui, server, focus
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError('Android framework did not recover')


def test():
    assert sh('getprop ro.product.device') == 'corvette'
    assert sh('getenforce') == 'Enforcing'
    assert sh('getprop sys.boot_completed') == '1'
    if exists(tmp):
        raise RuntimeError('Staging directory already exists: ' + tmp)
    for target, old in old_hashes.items():
        actual = sha(target)
        if actual != old:
            raise RuntimeError(f'Unexpected current file {target}: {actual}')
    if sha(ui_old) != old_hashes[ui_target]:
        raise RuntimeError('Original temporary UI source missing')
    audio_pid = pid('android.hardware.audio.service')
    audio_mode = sh('dumpsys audio | grep mAudioModeOwner:')
    old_ui = pid('com.android.systemui')
    print('audio before', audio_pid, audio_mode.strip())

    mounted = []
    try:
        stage()
        sh('umount -l ' + ui_target)
        mounted.append(ui_target)
        if sha(ui_target) == old_hashes[ui_target]:
            raise RuntimeError('Original SystemUI did not reappear after unmount')
        original_ui = sha(ui_target)
        print('stock SystemUI restored under mountpoint', original_ui[:16])
        sh('mount -o bind ' + tmp + '/' + files[ui_target][0] + ' ' + ui_target)
        for target in files:
            if target == ui_target:
                continue
            sh('mount -o bind ' + tmp + '/' + files[target][0] + ' ' + target)
            mounted.append(target)
        for target, (name, expected, owner, mode, label) in files.items():
            if sha(target) != expected:
                raise RuntimeError('Mounted hash mismatch: ' + target)
            if sh('stat -c %i ' + target) != inode(tmp + '/' + name):
                raise RuntimeError('Bind mount inode mismatch: ' + target)
        composer_mount = [l for l in mountinfo() if l.split()[4] == composer_target][0]
        if 'nosuid' in composer_mount.split()[5].split(','):
            raise RuntimeError('Composer bind mount unexpectedly has nosuid')
        print('mounts verified:', len(mounted), 'composer mount options', composer_mount.split()[5])

        composer = restart_composer()
        verify_loaded(composer, [t for t in files if t.startswith('/vendor/')])
        print('composer executable and SDM libraries loaded from staging')
        ui, server, focus = wait_framework(old_ui)
        print('framework PID', server, 'SystemUI PID', ui, focus[:110])
        verify_loaded(ui, [ui_target])
        print('SystemUI loaded new APK inode', inode(ui_target))
        print('composer credentials:', sh('grep -E "^(Name|Uid|Gid):" /proc/' + composer + '/status'))
        print('audio after', pid('android.hardware.audio.service'),
              sh('dumpsys audio | grep mAudioModeOwner:').strip(),
              'same PID:', pid('android.hardware.audio.service') == audio_pid)
        print('fingerprint:', sh("dumpsys fingerprint | grep -E 'HAL deaths|Current operation' || true"))
        print('crashes:', sh("logcat -d -b crash -t 60 | grep -E 'FATAL EXCEPTION|Process: ' | tail -4 || true") or 'none')
        print('dual-mount audio preserved:', sh('grep -c corvette-audio-donor /proc/self/mountinfo'))
    except BaseException:
        print('TEST FAILED, restoring previous temporary configuration')
        restore(mounted)
        raise


def status():
    assert sh('getprop ro.product.device') == 'corvette'
    for target, (name, expected, owner, mode, label) in files.items():
        actual = sha(target)
        print(target, actual[:16], 'new' if actual == expected else 'old/other', sh('stat -c %d:%i ' + target))
    print('composer pid', composer_pid())
    print('systemui pid', pid('com.android.systemui'))
    print('mounts:', sh("grep -c 'corvette-udfps' /proc/self/mountinfo"))


if __name__ == '__main__':
    if not __debug__ or sys.argv[1:] not in (['test'], ['status'], ['restore']):
        raise SystemExit('Use python -B port/udfps_trial.py test|status|restore')
    print(run('root'))
    try:
        run('wait-for-device')
        time.sleep(.6)
        if sh('id -u') != '0':
            raise RuntimeError('adb root failed')
        if sh('getprop ro.product.device') != 'corvette':
            raise RuntimeError('Wrong device')
        if sys.argv[1] == 'test':
            test()
            status()
        elif sys.argv[1] == 'status':
            status()
        else:
            mounts = sh('grep corvette-udfps /proc/self/mountinfo || true') if \
                exists(tmp) else ''
            mounted = [target for target in files
                       if any(line.split()[4] == target for line in mounts.splitlines())]
            restore(mounted)
    finally:
        print(run('unroot'))
        run('wait-for-device')
        time.sleep(.5)
        print('uid', sh('id -u'), sh('getenforce'))
