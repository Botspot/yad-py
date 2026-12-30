"""Calls to yad that were copied from real programs, for compare.py. None of them may need any changes to work with yad-py."""
import signal

OK, CANCEL, TERM = signal.SIGUSR1, signal.SIGUSR2, signal.SIGTERM
ICON = '/usr/share/pixmaps/debian-logo.png'
APPS = f'{ICON}\nAll Apps\nAll Apps/\nEverything in one list\n\n{ICON}\nInternet & more\nInternet & more/\nBrowsers <etc>\n#00AA00\n'
PI_APPS = ['--class', 'Pi-Apps', '--name', 'Pi-Apps', '--window-icon=' + ICON, '--title=Pi-Apps', '--separator=\\n']
DETAILS = ['--text-info', '--fontname=12', '--wrap', '--show-uri', '--text=<b>App</b> (installed)\n- Website: <a href="https://a.b">a.b</a>',
           '--image=' + ICON, '--image-on-top', '--geometry=480x600+320+50', '--skip-taskbar',
           f'--button=Scripts!{ICON}!Feel free to see how an app is installed!\nPerfect for learning.:6', f'--button=Uninstall!{ICON}:2']
SAVERS = ['--form', '--columns=2', '--separator=\\n', '--field=Wait: :NUM', '5!1..60',
          '--field=Settings...!!Installs the screensaver, then runs its settings.sh script.:FBTN', '/x/settings', '--field=minutes:RO', '',
          '--field=Preview!!Installs it.\nThe service will not be modified.:FBTN', '/x/preview', '', '--image-on-top',
          '--button=OK!!Installs.\nThe list will close when finished.:0', "--button=Cancel!!Don't make any changes.:2", '--button=Apply!!x:4']

CONSUMERS = {
    'pi-apps list': (
        [*PI_APPS, '--image=' + ICON, '--image-on-top', '--text', 'Message of the <b>day</b>', '--list', '--no-headers', '--column=:IMG',
         '--column=Name', '--column=Sysname:HD', '--column=tip:HD', '--column=@fore@:HD', '--tooltip-column=4', '--timeout=1',
         '--dclick-action', 'bash -c "echo %s"', '--select-action=bash -c "echo %s"', f'--button=!{ICON}!Search:bash -c "echo"',
         f'--button=!{ICON}!Settings:2', '--geometry=320x600+100+50'], APPS, ['Home', 'Down']),
    'pi-apps list settings button': (
        [*PI_APPS, '--list', '--column=Name', '--button=Settings:2', '--response=2'], 'a\n', OK),
    'pi-apps list replaced by new gui': ([*PI_APPS, '--list', '--column=Name'], 'a\n', TERM),
    'pi-apps details': ([*PI_APPS, *DETAILS], 'A description with a link: https://a.b/c\n', OK),
    'pi-apps search': (
        [*PI_APPS, '--title=Search', '--width=310', '--text=Search for apps.\nNot case-sensitive.', '--form', '--field=', 'last search',
         '--field=Search description:CHK', 'TRUE', '--field=Search website:CHK', 'TRUE', '--field=Search credits:CHK', 'FALSE'], None, ['Return']),
    'pi-apps multi-install': (
        [*PI_APPS, '--list', '--checklist', '--no-headers', '--column=:chk', '--column=:img', '--column=Name', '--column=hidden',
         '--hide-column=4', '--print-column=3', '--tooltip-column=4', '--width=310', '--height=400'],
        f'TRUE\n{ICON}\none\ntip\nFALSE\n{ICON}\ntwo\ntip\nTRUE\n\nthree\n\n', OK),
    'pi-apps category editor': (
        ['--list', '--editable', '--editable-cols=3', '--multiple', '--print-all', '--dclick-action=true', '--column=:IMG', '--column=App',
         '--column=Category', '--separator=|', '--width=400', '--height=400'], f'{ICON}\none\nTools\n{ICON}\ntwo\n\n', OK),
    'pi-apps question': (
        ['--form', '--field=Choice one:FBTN', '--field=Choice two:FBTN', '--no-escape', '--undecorated', '--fixed', '--borders=20',
         '--no-buttons', '--scroll', '--timeout=1', 'bash -c "echo 1; kill $YAD_PID"', 'bash -c "echo 2; kill $YAD_PID"'], None, ['space']),
    'pi-apps notification': (
        ['--form', '--text=Updates are available', '--geometry=260+500+300', '--on-top', '--skip-taskbar', '--undecorated', '--close-on-unfocus',
         '--timeout=1', '--button=Details:0', '--button=Close:2'], None, None),
    'pi-apps create app': (
        ['--form', '--field=Name', '--field=Icon::FL', '--field=Description:TXT', '--field=Compatibility::CB', '--info', 'my app', ICON,
         'some\\ntext', '64bit only!^both!32bit only'], None, OK),
    'screensavers list': (['--list', '--geometry=200x500+100+50', '--class', 'screensaver', '--title= ', '--no-headers', '--column=item',
                           '--select-action=echo', '--no-buttons', '--timeout=1'], 'Bad Apple\nFlurry\n', ['Down']),
    'screensavers options': (['--geometry=400x500+300+50', *SAVERS], None, OK),
    'screensavers options replaced': (SAVERS, None, TERM),
    'bvm window': (
        ['--window-icon', ICON, '--class', 'bvm', '--name', 'bvm', '--title', 'BVM', '--form', '--center', '--width', '400', '--no-buttons',
         '--focus-field=1', '--timeout=1', f'--field=Boot!{ICON}!Start the VM:FBTN', '--field=Mode:CB', '--field=Install:FBTN',
         '@bash -c \'printf "1:@disabled@\\n2:x!^y\\n3:@disabled@\\n"; echo ran "$0" "$1" >&2\' %2 a', 'fast!^slow', '@disabled@'], None, ['space']),
    'bvm folder': (['--window-icon', ICON, '--title', 'BVM', '--center', '--directory', '--file', '--save', '--width', '500',
                    '--filename=/usr/share', '--text=/x already exists.\nProceed only if you know.'], None, CANCEL),
    'power tools installer': (['--list', '--no-click', '--no-columns', '--separator=\\n', '--column=Package', '--print-column=2', '--width=300'],
                              'one\ntwo\n', ['Home', 'Return']),
    'power tools devices': (
        ['--list', '--no-headers', '--no-click', '--separator=\\n', '--column=Device', '--column=Size:SZ', '--column=bytes:HD', '--print-column=1',
         '--image=' + ICON, '--width=530', '--height=260', '--center', f'--button=Home!{ICON}!Back to Home:5', f'--button=!{ICON}!tip.:3',
         f'--button=View!{ICON}!Look.:0'], '/dev/sda\n32000000000\n1\n', ['Home', 'Return']),
    'power tools scanning': (['--progress', '--pulsate', '--title=Scanning', '--auto-close', '--auto-kill', '--button=Cancel!x!:1'],
                             '# Scanning devices...\n', None),
    'power tools flash': (['--form', '--separator=\\n', '--center', '--width=500', '--height=100', '--text=This flashes SD cards.', '--field=From:SFL',
                           '/x.img', '--field=To:CBE', '/dev/sda 32G!/dev/sdb', f'--button=Cancel!{ICON}!:1', f'--button=Refresh!{ICON}!tip.:2',
                           '--response=2'], None, OK),
    'power tools done': (['--wrap', '--text=Flashing complete.\\nThat took 5 seconds.', '--fore=red', '--title=x', '--button=OK:0'], None, OK),
}
