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
root = pathlib.Path(os.environ.get('CORVETTE_AUDIO_TRIAL_DIR', 'out/audio-donor-test'))
tmp = '/dev/corvette-audio-donor'
files = {
    'hw/audio.primary.pineapple.so': '4433061877f145b663a85ea15dd1e8dc7340283cbc028564c11ec93cc8673261',
    'libar-pal.so': 'bb80a0f769d800d9cbbe50b69e9f879c7f7f406af64c739a139b8e8b470c521b',
    'libagm.so': '65fc6d9cc5621920951975e9d4d661f12692116f103897a4bf7db3a304bad208',
}
paths = {'/vendor/lib64/'+n: tmp+'/'+n.split('/')[-1] for n in files}
dsp = '/vendor/lib/rfsa/adsp'
mirror = '/dev/corvette-dsp'
dsp_files = {
    'libsixth_rx_v3_5_21.so': 'de2c631441d03adbaa208ab3a0ca7283aaaaf37f79b4f19b2ed247f6f4ea662b',
    'nlc_bgth_v1_5.so': 'cf11d9e9d8e48783024c737657a159c49f7ad2298aa7d163795b9ccb74e87540',
    'capi_opve_v2_0.so': 'c3b9d323654b125aa5937329071b84c101c6e70d5208b5af7678d1ae41592b8a',
}


def run(*args):
    return subprocess.check_output(adb+list(args), text=True, timeout=15).strip()


def sh(cmd):
    return run('shell', cmd)


def hashes(directory):
    return {line.split('/')[-1]: line.split()[0]
            for line in sh('sha256sum '+directory+'/*').splitlines()}


def mount_dsp():
    original = hashes(dsp)
    assert len(original) == 16 and not original.keys() & dsp_files.keys()
    sh('mkdir -m 755 '+mirror)
    sh('cp -p '+dsp+'/* '+mirror+'/')
    for name in dsp_files:
        sh('cp /odm/lib/rfsa/adsp/'+name+' '+mirror+'/')
    sh('chown root:shell '+mirror)
    sh('chcon -R u:object_r:vendor_file:s0 '+mirror)
    assert hashes(mirror) == original | dsp_files
    sh('mount -o bind '+mirror+' '+dsp)


def unmount_dsp():
    assert sh('stat -c %d:%i '+dsp) == sh('stat -c %d:%i '+mirror)
    sh('umount -l '+dsp)
    sh('rm '+mirror+'/*')
    sh('rmdir '+mirror)


def restart():
    old = sh('getprop init.svc_debug_pid.vendor.audio-hal')
    sh('setprop ctl.restart vendor.audio-hal')
    for _ in range(20):
        time.sleep(.5)
        pid = sh('getprop init.svc_debug_pid.vendor.audio-hal')
        if pid.isdigit() and pid != old and sh('getprop init.svc.audioserver') == 'running':
            maps = sh('cat /proc/'+pid+'/maps')
            if all(p in maps for p in paths):
                print('HAL PID', pid)
                return maps
    raise RuntimeError('HAL load failed')


def restore(mounted):
    for path in reversed(mounted):
        sh('umount -l '+path)
    if mounted:
        restart()
    for src in paths.values():
        sh('rm -f '+src)
    sh('rmdir '+tmp)


def test():
    mounted = []
    sh('mkdir -m 700 '+tmp)
    try:
        for (path, src), expected in zip(paths.items(), files.values()):
            local = root/src.split('/')[-1]
            assert hashlib.sha256(local.read_bytes()).hexdigest() == expected
            run('push', str(local), src)
            sh('chown 0:0 '+src)
            sh('chmod 644 '+src)
            label = sh('ls -Z '+path).split()[0]
            assert label == 'u:object_r:vendor_file:s0'
            sh('chcon '+label+' '+src)
            assert sh('sha256sum '+src).split()[0] == expected
        assert 'mMode=0,' in sh('dumpsys audio | grep mAudioModeOwner:')
        for path, src in paths.items():
            sh('mount -o bind '+src+' '+path)
            mounted.append(path)
        maps = restart()
        for path, src in paths.items():
            inode = sh('stat -c %i '+src)
            assert any(line.endswith(path) and line.split()[4] == inode for line in maps.splitlines())
            print(path, inode)
        assert 'AUDIO_OUTPUT_FLAG_PRIMARY' in sh('dumpsys media.audio_flinger')
    except BaseException:
        restore(mounted)
        raise


if __name__ == '__main__':
    if not __debug__ or sys.argv[1:] not in (['test'], ['restore']):
        raise SystemExit('Use python -B port/audio_trial.py test|restore')
    assert sh('getprop ro.product.device') == 'corvette'
    assert 'mMode=0,' in sh('dumpsys audio | grep mAudioModeOwner:')
    print(run('root'))
    try:
        run('wait-for-device')
        assert sh('id -u') == '0' and sh('getenforce') == 'Enforcing'
        if sys.argv[1] == 'test':
            assert sh('sha256sum '+next(iter(paths))).split()[0] == '8430a34c4531ababf4b1f7715b03fd973f5253baefd7131fdb6bbdf6ea62a416'
            mount_dsp()
            try:
                test()
            except BaseException:
                unmount_dsp()
                raise
        else:
            for path, src in paths.items():
                assert sh('stat -c %d:%i '+path) == sh('stat -c %d:%i '+src)
            unmount_dsp()
            restore(list(paths))
    finally:
        print(run('unroot'))
        run('wait-for-device')
        print('uid', sh('id -u'), sh('getenforce'))
