# Physical position of each LED Matrix (confirmed by the owner, by eye)

| by-path suffix | tty at time of test | physical side |
|---|---|---|
| usb-0:4.2:1.0 | ttyACM1 | left |
| usb-0:3.3:1.0 | ttyACM0 | right |

First attempt (frame sent straight to a sleeping panel) lit nothing; second
attempt (wake with a Version query, wait for reply, then send) worked.
The port numbers depend on which bay a module sits in, so they describe
this machine's layout, not a fixed rule.
