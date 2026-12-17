# Deterministic power control for the Pro-Ject PreBox DS2

How Home Assistant switches the Pro-Ject PreBox DS2 reliably on or off,
although its remote only has a power *toggle*. The design closes the loop
with a power-metering plug: Home Assistant sees whether the amp is on, sends
the toggle only when needed, and checks that it worked.

Status: implemented in Home Assistant on 2026-12-17 (sections 4.1–4.5), with
the values measured in [section 5](#5-values-to-measure). The tests that
switch the amp are still open ([section 7](#7-test-plan)). It needs no
firmware change. It builds on the learned buttons from
[Training IR remotes](train-ir-remote.md).

## 1. Problem

The learned buttons `button.ir_pro_ject_prebox_ds2_power_on` and
`button.ir_pro_ject_prebox_ds2_power_off` look like discrete commands, but
both send the same RC5 power toggle. Pressing "Power on" switches an amp that
is already on *off*. Sometimes a press does nothing at all. The automations
"Fernsehton auf das Hifi-System" (power on) and "Apple TV turned off" (power
off) inherit both faults.

## 2. Findings

Hardware test on 2026-12-13, with the blaster `raspir-blaster-wz` sending
frames through `home/ir_blaster/send`.

### Codes

The PreBox remote uses RC5, address 18, 36 kHz carrier. All learned buttons
decode as follows:

| Button | RC5 command | Toggle bit of the learned frame |
| --- | --- | --- |
| Input 1 … Input 5 | 1 … 5 | alternating |
| Vol+ | 14 | 1 |
| Vol− | 16 | 1 |
| "Power on" | 28 | 1 |
| "Power off" | 28 | 0 |

"Power on" and "Power off" are the same command, power toggle, with the two
values of the toggle bit.

### Toggle bit suppression

The amp ignores a frame whose toggle bit equals that of the **last frame it
received, of any command**, including frames it ignored. It treats such a
frame as "key still held". This has no timeout: a press minutes later is
still ignored. Presses on the original remote count too. A single learned
button can therefore never switch the amp reliably: whether it works depends
on what the amp received last.

Observed sequence (2026-12-13): the amp in standby ignored command 28 with
toggle bit 0 (twice), woke up on toggle bit 1, and then went to standby on
toggle bit 0.

The first version of this document assumed that the memory held only the
last *accepted power* frame. A failure on 2026-12-17 disproved it: the amp
ignored a power frame with toggle bit 0 that came 22 s after "Input 1",
which also has toggle bit 0. Controlled presses the same evening (UTC; "last"
is the toggle bit of the previous frame the amp received):

| Time | Frame | Last | Amp |
| --- | --- | --- | --- |
| 20:26:35 | Power T0 | 0 (power T0, ignored) | ignored |
| 20:27:27 | Power T1 | 0 | turned off |
| 20:30:07 | Power T1 | 1 | ignored |
| 20:30:47 | Power T0 | 1 | turned on |
| 20:31:00 | Power T1 | 0 | turned off |
| 20:31:30 | Power T1 | 1 | ignored |
| 20:32:10 | Power T0 | 1 | turned on |

At 20:27:27 the last *accepted* power frame was T1 (17:41), yet T1 was
accepted, which rules out the old rule. All learned PreBox frames are RC5
address 18; their toggle bits: Input 1, 3, 5 and "Power off" 0; Input 2, 4,
Vol+, Vol− and "Power on" 1.

Open question: on 2026-12-17 at 05:17 a power T0 was accepted although the
previous frame sent by Home Assistant (Input 1, 04:32) also had toggle bit 0.
Most likely the original remote was used in between; the blaster's receiver
does not see it (no remote frame in two days of its events).

### No discrete codes for power on

All RC5 commands 0–63 on address 18, except the known ones above, were sent
to the amp in standby, each with both toggle bits. None woke it. The test
frames were synthesized with exact 889 µs half-bits. A synthesized power
toggle woke the amp, so the frames themselves are valid. **The PreBox has no
discrete power-on code.**

The search for a discrete power-off code (the same scan with the amp on) was
not done. It risks changing input, volume or settings, and the closed loop
below makes it unnecessary.

## 3. Goal

- **One toggle button** for people: amp on → press → amp off; amp off → press
  → amp on. Every press switches the amp, whatever was sent before.
- **Fixed targets for automations:** an automation says "on" or "off" and
  never switches the amp the wrong way.
- **Feedback:** a failed switch is reported, not silently ignored.

### Non-goals

- Discrete power codes: the amp has no power-on code (section 2).
- Switching the amp's mains power: the relay of the "Amp Switch" plug
  (`switch.wohnzimmer_amp_switch`) always stays on. The plug only measures
  whether the amp is on. Whether the amp starts up when power comes back is
  unknown, and cutting a live preamp can thump the speakers.
- Firmware changes: everything runs in Home Assistant.
- Other devices: the pattern applies to any toggle-only device, but this
  document covers the PreBox only.

## 4. Design

### 4.1 Entities

| Entity | Kind | Purpose |
| --- | --- | --- |
| `sensor.wohnzimmer_amp_switch_current_power` | Tapo P115 plug "Amp Switch" | Power draw in W |
| `binary_sensor.prebox_on` | Threshold helper "PreBox on" | `on` while the power draw is above the threshold |
| `script.prebox_set_power` | Script, field `target` | Brings the amp into state `on` or `off` |
| `script.prebox_power_toggle` | Script | Switches the amp to the opposite state |
| `button.ir_pro_ject_prebox_ds2_power_on` | learned MQTT button | Power toggle with toggle bit 1, internal |
| `button.ir_pro_ject_prebox_ds2_power_off` | learned MQTT button | Power toggle with toggle bit 0, internal |

The two learned buttons keep their entity IDs, so nothing needs to be
learned again. Their display names change to "Power toggle (T1)" and "Power
toggle (T0)" (entity registry name override), and they are hidden. They stay
building blocks for the scripts.

The Threshold helper attaches itself to the plug's device, so Home Assistant
named it `binary_sensor.wohnzimmer_amp_switch_prebox_on` (friendly name "Amp
Switch PreBox on"); it was renamed to `binary_sensor.prebox_on` right after
it was created.

### 4.2 State: `binary_sensor.prebox_on`

The state comes from a Threshold helper (Settings → Devices & services →
Helpers → Threshold) on `sensor.wohnzimmer_amp_switch_current_power`. Its
upper limit is between the standby draw and the on draw, with a hysteresis
that keeps it from flickering near the limit: upper limit 1.4 W, hysteresis
0.2 W, from the measured values ([section 5.3](#53-threshold-helper)). A
native helper avoids a template sensor.

### 4.3 Switching: `script.prebox_set_power`

Input: `target` (`on` or `off`). Mode: `queued` (up to 5), so a second call
while one is running waits for it to finish instead of being rejected. Each
queued run reads the state again in step 1, so a repeated request sends
nothing. `single` was the first choice and caused the failure of
2026-12-17 ([section 2](#toggle-bit-suppression)): an automation whose call
was rejected went on and sent "Input 1" between the two presses of the
running call.

0. If `binary_sensor.prebox_on` is `unavailable` or `unknown`: send a
   persistent notification and stop with an error. Nothing is sent, because
   without the state the script cannot know which way it would switch.
1. If `binary_sensor.prebox_on` already equals `target`: stop, nothing is
   sent.
2. Press "Power toggle (T1)". Wait up to `confirm_timeout` for the sensor to
   reach `target`. If it does: done.
3. Otherwise the amp ignored toggle bit 1, so the last frame it received
   had toggle bit 1, and now step 2's frame has too. Press "Power toggle
   (T0)" and wait again. If the sensor reaches `target`: done.
4. Otherwise: send a persistent notification ("PreBox did not switch to
   `target`") and stop with an error. No further tries, so a broken path
   (blaster offline, aim, amp unplugged) cannot make the script toggle back
   and forth.

Steps 2 and 3 cover both possible states of the amp's toggle memory, so one
of them is always accepted, **provided no other PreBox frame reaches the amp
between them**: during the up to 40 s wait, a frame with toggle bit 0 (Input
1, 3, 5, or the original remote) makes step 3's T0 look like a held key.
Queued mode keeps the script's own callers from doing that; a dashboard
Input or Vol button or the original remote still can. The order T1 → T0 is
arbitrary: whichever frame the amp ignores costs one `confirm_timeout`.

The amp can also wake up late: if step 2's frame was accepted but the power
draw rose only after `confirm_timeout`, step 3 switches the amp back.
`confirm_timeout` must therefore be longer than the slowest measured switch
(section 5).

As implemented (Settings → Automations & scenes → Scripts → "PreBox set
power", YAML view; the `alias`/`note` texts of the steps are left out and the
description is shortened):

```yaml
alias: PreBox set power
description: >-
  Brings the Pro-Ject PreBox DS2 into state on or off. ... The Amp Switch
  relay is never switched.
icon: mdi:amplifier
mode: queued
max: 5
fields:
  target:
    name: Target
    description: State the amp should end in.
    required: true
    selector:
      select:
        options: ["on", "off"]
sequence:
  - if:
      - condition: state
        entity_id: binary_sensor.prebox_on
        state: ["unavailable", "unknown"]
    then:
      - action: persistent_notification.create
        data:
          title: PreBox
          message: >-
            PreBox power state unknown (Amp Switch plug unavailable),
            nothing sent.
          notification_id: prebox_power
      - stop: "Power state unknown"
        error: true
  - if:
      - condition: template
        value_template: "{{ is_state('binary_sensor.prebox_on', target) }}"
    then:
      - stop: "Already {{ target }}"
  - action: button.press
    target:
      entity_id: button.ir_pro_ject_prebox_ds2_power_on   # toggle bit 1
  - wait_template: "{{ is_state('binary_sensor.prebox_on', target) }}"
    timeout: "00:00:40"   # confirm_timeout, section 5.4
    continue_on_timeout: true
  - if:
      - condition: template
        value_template: "{{ not wait.completed }}"
    then:
      - action: button.press
        target:
          entity_id: button.ir_pro_ject_prebox_ds2_power_off   # toggle bit 0
      - wait_template: "{{ is_state('binary_sensor.prebox_on', target) }}"
        timeout: "00:00:40"
        continue_on_timeout: true
      - if:
          - condition: template
            value_template: "{{ not wait.completed }}"
        then:
          - action: persistent_notification.create
            data:
              title: PreBox
              message: >-
                PreBox did not switch {{ target }}. Check the IR blaster,
                its aim, and the amp's mains power.
              notification_id: prebox_power
          - stop: "No state change"
            error: true
```

Both notifications use the same `notification_id`, so a new one replaces
the last instead of piling up.

`wait_template` (not `wait_for_trigger`) is right here: it passes at once if
the state is already reached, which happens when the sensor reports quickly.
The templates compare the sensor with the script's own field, which a native
state condition cannot do.

### 4.4 Toggle script and dashboard

`script.prebox_power_toggle`, mode `single`: if `binary_sensor.prebox_on` is
`on`, it calls `script.prebox_set_power` with `target: "off"`, otherwise
with `target: "on"`. An `unavailable` or `unknown` state takes the second
branch, and `prebox_set_power` then stops at step 0 without sending
anything. All its conditions are native.

The dashboard does not use the toggle script. The "Amp" view of the "Media
Control" dashboard keeps its two buttons "Power on" and "Power off"
(Bubble Card sub-buttons). Each starts `script.prebox_set_power` with a fixed
target, so a button can never switch the amp the wrong way:

```yaml
tap_action:
  action: perform-action
  perform_action: script.turn_on
  target:
    entity_id: script.prebox_set_power
  data:
    variables:
      target: "on"   # "off" on the Power off button
```

`script.turn_on` starts the script and returns at once. Calling
`script.prebox_set_power` directly would block the tap until the script ends,
up to 80 s. The hidden learned buttons are no longer on the dashboard.

### 4.5 Automations

| Automation | Before | Now |
| --- | --- | --- |
| Fernsehton auf das Hifi-System (displayed as "Apple TV turned on: TV sound to Hifi") | pressed "Power on", then switched on the DMP-A6 and selected PreBox input 1 | `script.prebox_set_power`, `target: "on"`, then input 1, in parallel with the DMP-A6 steps |
| Apple TV turned off | pressed "Power off" | `script.prebox_set_power`, `target: "off"` |

Both call the script with `action: script.prebox_set_power`, which waits for
it to finish, including the time a queued call waits for a running one (Apple
TV switched off and on again quickly).

Both automations run in `mode: queued` (up to 5), not the default `single`:
an "off" run can take up to 80 s, and in `single` mode a second "off" trigger
during that time was dropped (2026-12-17, 21:23:15). After off → on → off
within 80 s the amp would have stayed on. Queued runs are safe because
`prebox_set_power` reads the state before it sends anything. In "Fernsehton auf das Hifi-System" a
`parallel` action runs
two sequences:

1. "PreBox: einschalten, dann Eingang 1": `script.prebox_set_power` with
   `target: "on"`, then the learned "Input 1" button. The input is sent only
   once the amp is on.
2. "DMP-A6: einschalten und Ein-/Ausgang setzen": the unchanged DMP-A6
   steps (power on if off, wait for the boot, select optical input and
   analog RCA output).

Without `parallel`, confirming the amp's state (up to 30 s, the plug's poll
interval) would delay the DMP-A6 boot (about 1 min). If the PreBox fails to
switch, the script's error ends the automation run with an error, after the
notification.

## 5. Values to measure

Measured with the plug in place, before the helper and scripts are created.

### 5.1 Plug

A TP-Link Tapo P115 (Wi-Fi, firmware 1.4.8), named "Amp Switch", in the
Wohnzimmer. It runs on the custom `tapo` integration (HACS, 3.5.4), which
polls the plug every 30 s, always at :00 and :30. The plug cannot push a
change. Its power sensor is `sensor.wohnzimmer_amp_switch_current_power`
([section 4.1](#41-entities)). The relay
`switch.wohnzimmer_amp_switch` stays on.

### 5.2 Measurements

Recorded from 2026-12-16 16:49 to 2026-12-17 21:00, with the amp switched by
the learned IR buttons:

| Value | Measured | Used for |
| --- | --- | --- |
| Standby draw | 0.0 W: below what the plug can measure | Threshold lower side |
| On draw | 1.88–2.16 W, hourly means 2.01–2.04 W | Threshold upper side, hysteresis |
| Plug reporting delay | up to 30 s (poll interval); the sensor changed 23–24 s after each IR press | `confirm_timeout` |
| Switch time | not resolvable with 30 s polling, below 24 s | `confirm_timeout` |

| IR press | Power draw |
| --- | --- |
| 2026-12-16 18:52 "Power off" | → 0 W |
| 2026-12-16 19:19 "Power on" | → about 2 W, all night |
| 2026-12-17 06:17:36 "Power off" | 0 W from 06:18:00 |
| 2026-12-17 18:41:07 "Power on" | 2.07 W from 18:41:30 |

One reading of 1.003 W (2026-12-17 16:55, no IR press, 0 W again 30 s
later) is unexplained: the original remote or a short wake-up. The threshold
must stay clear of it.

Standby and "amp unplugged behind the plug" both read 0 W and cannot be told
apart. For the script that is the failure case "amp unplugged"
([section 6](#6-failure-cases)): both presses without effect, notification.

### 5.3 Threshold helper

Upper limit 1.4 W, hysteresis 0.2 W: `binary_sensor.prebox_on` turns `on`
above 1.6 W and `off` below 1.2 W. That leaves 0.28 W to the lowest on
reading and 0.2 W to the stray 1.003 W reading.

### 5.4 `confirm_timeout`

`confirm_timeout` = slowest switch time + reporting delay + margin. The first
guess, 8 s, is too short for this plug: the sensor changes only at the
next poll, up to 30 s after the press, so step 2 would always time out,
and step 3 would switch the amp back (the late wake-up case of
[section 4.3](#43-switching-scriptprebox_set_power)). Two ways out:

- **Wait for the poll:** `confirm_timeout` = 40 s. This is what the script
  in [section 4.3](#43-switching-scriptprebox_set_power) does. A switch then
  takes up to about 30 s, a failure up to 80 s before the notification.
- **Force a reading:** after each press, wait a few seconds, then call
  `homeassistant.update_entity` on the power sensor, so the reading does not
  wait for the next poll. `confirm_timeout` then depends on the switch time,
  which must first be measured this way.

Whether the integration's options allow a shorter poll interval is not
checked: reading its options flow failed.

### 5.5 Mains power

After the relay was switched off and on during setup (2026-12-16 16:58), the
amp drew about 2 W, that is, it was on, with no IR press. The amp may start
on when power returns, or it may restore its last state. This is one
observation, not a test: the non-goal on switching mains power
([section 3](#non-goals)) stays as it is.

## 6. Failure cases

| Case | Result |
| --- | --- |
| Toggle bit 1 ignored | Step 3 sends toggle bit 0: switched after one extra timeout |
| Blaster offline | The learned buttons are unavailable, `button.press` fails, the script ends with an error |
| IR path blocked, amp unplugged | Both presses without effect: notification, script ends with an error |
| Amp switched with the original remote | The sensor follows, the next call sees the real state |
| Plug unavailable | `binary_sensor.prebox_on` is `unavailable`: step 0 stops with a notification, nothing is sent |
| Double press of the toggle button | The toggle script's `single` mode ignores the second press |
| Several requests in a row (dashboard taps, automations) | `prebox_set_power` runs them one after the other; each reads the state first, so the amp ends in the state of the last request |
| Another PreBox frame between the two presses (dashboard Input/Vol button, original remote) | It can mask step 3's frame: both presses without effect, notification; the next call switches correctly |

## 7. Test plan

| # | Test | Expected | Result |
| --- | --- | --- | --- |
| 1 | Amp off, tap "Power on" on the dashboard | The amp turns on within about 30 s, `binary_sensor.prebox_on` goes `on` | passed 2026-12-17 via the retry: T1 ignored (the last frame was T1), T0 accepted after 40 s, `on` after 53 s. Three more taps (off, on, on) ran queued in order, each as the rule in section 2 predicts |
| 2 | Amp on, tap "Power off" | The amp turns off | open |
| 3 | Switch the amp with its own remote, then run the toggle script | It still switches (checks the toggle-bit retry, up to about 70 s) | open |
| 4 | Amp on, run `script.prebox_set_power` with `target: "on"` | Stops at "Already on", nothing sent | passed 2026-12-17: the trace ends at step 1, no button pressed |
| 5 | Block the IR path, tap "Power on" with the amp off | Notification after two timeouts (80 s), the script ends with an error | open |
| 6 | Disable `sensor.wohnzimmer_amp_switch_current_power`, run the toggle script | Notification, nothing sent | open |
| 7 | Apple TV on, then off | Amp on and input 1 selected, DMP-A6 on with its input and output set; then amp off. Repeated with the amp already in the target state: nothing sent | open |
| 8 | Amp on, Apple TV off and on again within about 20 s (the failure of 2026-12-17) | The "off" run ends first, then the queued "on" run switches the amp on and only then sends Input 1 | open |

Test 6 disables the sensor entity instead of unplugging the plug: unplugging
it would also cut the amp's mains power. Enable the entity again afterwards.
