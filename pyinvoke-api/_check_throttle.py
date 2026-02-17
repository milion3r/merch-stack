from invoke_api import _openclaw_exec
import re

r = _openclaw_exec('vcgencmd get_throttled')
print('Throttle raw:', r['stdout'])

m = re.search(r'0x(\w+)', r['stdout'])
if m:
    val = int(m.group(1), 16)
    print('\n=== Throttle Flags Decode ===')
    flags = {
        0: 'Under-voltage detected (NOW)',
        1: 'Arm frequency capped (NOW)',
        2: 'Currently throttled (NOW)',
        3: 'Soft temperature limit active (NOW)',
        16: 'Under-voltage has occurred (PAST)',
        17: 'Arm frequency capping has occurred (PAST)',
        18: 'Throttling has occurred (PAST)',
        19: 'Soft temperature limit has occurred (PAST)',
    }
    for bit, desc in flags.items():
        active = 'YES' if val & (1 << bit) else 'no'
        print(f'  BIT {bit:2d}: {active:3s} - {desc}')

# Check kernel logs for throttle events
print('\n=== Kernel Throttle Logs ===')
r2 = _openclaw_exec('dmesg | grep -i -E "throttl|undervolt|voltage" | tail -20', timeout=10)
print(r2['stdout'] if r2['stdout'] else '(no kernel throttle messages)')

# Check uptime and boot time
print('\n=== System Info ===')
r3 = _openclaw_exec('uptime -s', timeout=5)
print('Boot time:', r3['stdout'])
r4 = _openclaw_exec('uptime -p', timeout=5)
print('Uptime:', r4['stdout'])

# Check syslog for thermal events
print('\n=== Syslog Thermal Events ===')
r5 = _openclaw_exec('journalctl -k --no-pager | grep -i -E "throttl|thermal|temperature|volt" | tail -20', timeout=10)
print(r5['stdout'] if r5['stdout'] else '(no journal thermal events)')
