# How this looks in a README

Rendering experiment on a lab branch, not product documentation.

## library-passed

> **Must always hold:** `oneCopy` <sub>(its manifest has no `invariant_meaning`)</sub>

**3 scenarios the author wrote.** Follow a rail to the name at its end: that is one scenario. Scenarios share a rail until they differ. At a big dot the state changes to the one in bold and the rail takes its colour. At a small dot it stays; ‘quotes’ are what the step answered.

```mermaid
---
config:
  gitGraph:
    parallelCommits: true
    rotateCommitLabel: false
    showBranches: false
    mainBranchName: b0
    mainBranchOrder: 0
  themeCSS: ".commit-label-bkg{display:none}.tag-label-bkg,.tag-hole{display:none}.commit-label{transform:translateY(-35px);font-size:13px}.tag-label{font-size:12px!important}.arrow{stroke-width:5px!important}.commit-bullets circle:nth-of-type(1){fill:#8c959f!important;stroke:#8c959f!important}.commit-bullets circle:nth-of-type(1),.commit-bullets circle:nth-of-type(11),.commit-bullets circle:nth-of-type(30),.commit-bullets circle:nth-of-type(32){r:4.5px}.commit-arrows path:nth-of-type(1),.commit-arrows path:nth-of-type(2){stroke:#8c959f!important}.commit-bullets circle:nth-of-type(2),.commit-labels g:nth-of-type(2),.commit-bullets circle:nth-of-type(4),.commit-labels g:nth-of-type(4),.commit-bullets circle:nth-of-type(6),.commit-labels g:nth-of-type(6),.commit-bullets circle:nth-of-type(7),.commit-labels g:nth-of-type(7),.commit-bullets circle:nth-of-type(9),.commit-labels g:nth-of-type(9),.commit-bullets circle:nth-of-type(10),.commit-labels g:nth-of-type(10),.commit-arrows path:nth-of-type(11),.commit-bullets circle:nth-of-type(12),.commit-bullets circle:nth-of-type(13),.commit-labels g:nth-of-type(13),.commit-bullets circle:nth-of-type(15),.commit-labels g:nth-of-type(15),.commit-bullets circle:nth-of-type(16),.commit-labels g:nth-of-type(16),.commit-bullets circle:nth-of-type(18),.commit-labels g:nth-of-type(18),.commit-bullets circle:nth-of-type(19),.commit-labels g:nth-of-type(19),.commit-arrows path:nth-of-type(20),.commit-bullets circle:nth-of-type(21),.commit-bullets circle:nth-of-type(22),.commit-labels g:nth-of-type(22),.commit-bullets circle:nth-of-type(24),.commit-labels g:nth-of-type(24),.commit-bullets circle:nth-of-type(26),.commit-labels g:nth-of-type(26),.commit-bullets circle:nth-of-type(28),.commit-labels g:nth-of-type(28),.commit-bullets circle:nth-of-type(29),.commit-labels g:nth-of-type(29),.commit-bullets circle:nth-of-type(31),.commit-labels g:nth-of-type(31),.commit-bullets circle:nth-of-type(33),.commit-labels g:nth-of-type(33),.commit-arrows path:nth-of-type(34),.commit-bullets circle:nth-of-type(35),.commit-labels g:nth-of-type(36),.commit-labels g:nth-of-type(37),.commit-labels g:nth-of-type(38),.commit-labels g:nth-of-type(39),.commit-labels g:nth-of-type(40),.commit-labels g:nth-of-type(41),.commit-labels g:nth-of-type(42),.commit-labels g:nth-of-type(43){display:none}.commit-bullets circle:nth-of-type(3),.commit-bullets circle:nth-of-type(27),.commit-bullets circle:nth-of-type(30),.commit-bullets circle:nth-of-type(32){fill:#9a6700!important;stroke:#9a6700!important}.commit-bullets circle:nth-of-type(3),.commit-bullets circle:nth-of-type(5),.commit-bullets circle:nth-of-type(8),.commit-bullets circle:nth-of-type(14),.commit-bullets circle:nth-of-type(17),.commit-bullets circle:nth-of-type(20),.commit-bullets circle:nth-of-type(23),.commit-bullets circle:nth-of-type(25),.commit-bullets circle:nth-of-type(27),.commit-bullets circle:nth-of-type(34){r:8px}.commit-labels .tag-label:nth-of-type(1),.commit-labels .tag-label:nth-of-type(2),.commit-labels .tag-label:nth-of-type(3),.commit-labels .tag-label:nth-of-type(4),.commit-labels .tag-label:nth-of-type(5),.commit-labels .tag-label:nth-of-type(6),.commit-labels .tag-label:nth-of-type(7),.commit-labels .tag-label:nth-of-type(8),.commit-labels .tag-label:nth-of-type(9),.commit-labels .tag-label:nth-of-type(10),.commit-labels .tag-label:nth-of-type(11),.commit-labels .tag-label:nth-of-type(12),.commit-labels .tag-label:nth-of-type(13){transform:translateY(-10px)}.commit-labels .tag-label:nth-of-type(1),.commit-labels .tag-label:nth-of-type(2),.commit-labels .tag-label:nth-of-type(3),.commit-labels .tag-label:nth-of-type(5),.commit-labels .tag-label:nth-of-type(6),.commit-labels .tag-label:nth-of-type(7),.commit-labels .tag-label:nth-of-type(8),.commit-labels .tag-label:nth-of-type(9),.commit-labels .tag-label:nth-of-type(10),.commit-labels .tag-label:nth-of-type(13){font-weight:700}.commit-arrows path:nth-of-type(3),.commit-arrows path:nth-of-type(4),.commit-arrows path:nth-of-type(21),.commit-arrows path:nth-of-type(22),.commit-arrows path:nth-of-type(27),.commit-arrows path:nth-of-type(28),.commit-arrows path:nth-of-type(29),.commit-arrows path:nth-of-type(30),.commit-arrows path:nth-of-type(31),.commit-arrows path:nth-of-type(32),.commit-arrows path:nth-of-type(33){stroke:#9a6700!important}.commit-bullets circle:nth-of-type(5){fill:#6e7781!important;stroke:#6e7781!important}.commit-arrows path:nth-of-type(5),.commit-arrows path:nth-of-type(6),.commit-arrows path:nth-of-type(7),.commit-arrows path:nth-of-type(12),.commit-arrows path:nth-of-type(13){stroke:#6e7781!important}.commit-bullets circle:nth-of-type(8),.commit-bullets circle:nth-of-type(11){fill:#bf3989!important;stroke:#bf3989!important}.commit-arrows path:nth-of-type(8),.commit-arrows path:nth-of-type(9),.commit-arrows path:nth-of-type(10){stroke:#bf3989!important}.commit-labels g:nth-of-type(12),.commit-labels g:nth-of-type(21),.commit-labels g:nth-of-type(35){transform-box:fill-box;transform:translate(calc(50% + -32px),-20px)}.commit-labels g:nth-of-type(12) .commit-label-bkg,.commit-labels g:nth-of-type(21) .commit-label-bkg,.commit-labels g:nth-of-type(35) .commit-label-bkg{display:inline!important;fill:#8c959f!important;opacity:.28!important;rx:9px;height:18px}.commit-labels g:nth-of-type(12) .commit-label,.commit-labels g:nth-of-type(21) .commit-label,.commit-labels g:nth-of-type(35) .commit-label{transform:translateY(1px)!important;font-style:italic}.commit-bullets circle:nth-of-type(14),.commit-bullets circle:nth-of-type(20),.commit-bullets circle:nth-of-type(23),.commit-bullets circle:nth-of-type(34){fill:#1b7c83!important;stroke:#1b7c83!important}.commit-arrows path:nth-of-type(14),.commit-arrows path:nth-of-type(15),.commit-arrows path:nth-of-type(16),.commit-arrows path:nth-of-type(23),.commit-arrows path:nth-of-type(24){stroke:#1b7c83!important}.commit-bullets circle:nth-of-type(17),.commit-bullets circle:nth-of-type(25){fill:#2f6fdb!important;stroke:#2f6fdb!important}.commit-arrows path:nth-of-type(17),.commit-arrows path:nth-of-type(18),.commit-arrows path:nth-of-type(19),.commit-arrows path:nth-of-type(25),.commit-arrows path:nth-of-type(26){stroke:#2f6fdb!important}.commit-arrows path:nth-of-type(35),.commit-bullets circle:nth-of-type(36),.commit-arrows path:nth-of-type(36),.commit-bullets circle:nth-of-type(37),.commit-arrows path:nth-of-type(37),.commit-bullets circle:nth-of-type(38),.commit-arrows path:nth-of-type(38),.commit-bullets circle:nth-of-type(39),.commit-arrows path:nth-of-type(39),.commit-bullets circle:nth-of-type(40),.commit-arrows path:nth-of-type(40),.commit-bullets circle:nth-of-type(41),.commit-arrows path:nth-of-type(41),.commit-bullets circle:nth-of-type(42),.commit-arrows path:nth-of-type(42),.commit-bullets circle:nth-of-type(43){visibility:hidden}"
---
gitGraph LR:
  commit id: "Start"
  commit id: "."
  commit id: "Request" tag: "Ready for pickup"
  branch b1 order: 1
  commit id: ". "
  commit id: "Request " tag: "Waiting"
  branch b2 order: 2
  commit id: ".  "
  commit id: ".   "
  commit id: "Lapse" tag: "Lapsed + Ready for pickup"
  commit id: ".    "
  commit id: ".     "
  commit id: "Collect" tag: "‘Not ready’"
  commit id: "An uncollected book moves on"
  checkout b1
  commit id: ".      "
  commit id: "Collect " tag: "Borrowed"
  commit id: ".       "
  commit id: ".        "
  commit id: "Give back" tag: "Returned + Ready for pickup"
  commit id: ".         "
  commit id: ".          "
  commit id: "Collect  " tag: "Borrowed"
  commit id: "The next reader gets it"
  checkout b0
  commit id: ".           "
  commit id: "Collect   " tag: "Borrowed"
  commit id: ".            "
  commit id: "Give back " tag: "Returned"
  commit id: ".             "
  commit id: "Request  " tag: "Ready for pickup"
  commit id: ".              "
  commit id: ".               "
  commit id: "Collect    " tag: "‘Pay the fine first’"
  commit id: ".                "
  commit id: "Pay fine" tag: "Fined: no"
  commit id: ".                 "
  commit id: "Collect     " tag: "Borrowed"
  commit id: "A fine blocks the next loan"
  commit id: ".                  "
  commit id: ".                   "
  commit id: ".                    "
  commit id: ".                     "
  commit id: ".                      "
  commit id: ".                       "
  commit id: ".                        "
  commit id: ".                         "
```

All **40 histories generated** from seed 5 passed too.

<details>
<summary>The same scenarios step by step, with their arguments</summary>

Usual arguments, left out below: **Request** reader `0` · **Give back** late `no` · **Pay fine** reader `0`.

| Scenario | Steps |
| :-- | :-- |
| The next reader gets it | <sub>1</sub>&nbsp;Request → **Ready for pickup** &ensp;<sub>2</sub>&nbsp;Request (reader `1`) → **Waiting** &ensp;<sub>3</sub>&nbsp;Collect → **Borrowed** &ensp;<sub>4</sub>&nbsp;Give&nbsp;back → **Returned**, **Ready for pickup** &ensp;<sub>5</sub>&nbsp;Collect → **Borrowed** |
| An uncollected book moves on | <sub>1</sub>&nbsp;Request → **Ready for pickup** &ensp;<sub>2</sub>&nbsp;Request (reader `1`) → **Waiting** &ensp;<sub>3</sub>&nbsp;Lapse → **Lapsed**, **Ready for pickup** &ensp;<sub>4</sub>&nbsp;Collect → ‘Not ready’ |
| A fine blocks the next loan | <sub>1</sub>&nbsp;Request → **Ready for pickup** &ensp;<sub>2</sub>&nbsp;Collect → **Borrowed** &ensp;<sub>3</sub>&nbsp;Give&nbsp;back (late `yes`) → **Returned**, Fined yes &ensp;<sub>4</sub>&nbsp;Request → **Ready for pickup** &ensp;<sub>5</sub>&nbsp;Collect → ‘Pay the fine first’ &ensp;<sub>6</sub>&nbsp;Pay&nbsp;fine → Fined no &ensp;<sub>7</sub>&nbsp;Collect → **Borrowed** |

</details>

> **Must always hold:** `oneCopy` <sub>(its manifest has no `invariant_meaning`)</sub>

**How the model reacts, over 43 histories.** Read across: a full block **moved** to the state it names, a thin line **stayed**, and × counts how often. An empty cell is a step no history took there; the receipt cannot say whether the model allows it.

<table><tr><th align="left">When <b>Hold</b> is</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt="">&nbsp;Ready&nbsp;for&nbsp;pickup</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="14" alt="">&nbsp;Waiting</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="14" alt="">&nbsp;Borrowed</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;Returned</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="14" alt="">&nbsp;Lapsed</th></tr><tr><td><b>Request</b><br><sub>A reader asks for the book</sub></td><td colspan="5">starts a new one: <img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt=""> <b>Ready for pickup</b> or <img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="14" alt=""> <b>Waiting</b></td></tr><tr><td><b>Collect</b><br><sub>A reader collects the book at the desk</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="14" alt="">&nbsp;<b>Borrowed</b>&nbsp;24×<br><sub>if not fined</sub><br><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;1×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;9×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;6×</td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;6×</td></tr><tr><td><b>Give&nbsp;back</b><br><sub>A reader returns the book, on time or late</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;14×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;16×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;<b>Returned</b>&nbsp;8×</td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;3×</td></tr><tr><td><b>Give&nbsp;back</b> <sub>for another Hold</sub><br><sub>A reader returns the book, on time or late</sub></td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt="">&nbsp;<b>Ready&nbsp;for&nbsp;pickup</b>&nbsp;6×</td><td valign="top" nowrap></td><td valign="top" nowrap></td><td valign="top" nowrap></td></tr><tr><td><b>Lapse</b><br><sub>The night job gives up on an uncollected hold</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="14" alt="">&nbsp;<b>Lapsed</b>&nbsp;14×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;14×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;5×</td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;4×</td></tr><tr><td><b>Lapse</b> <sub>for another Hold</sub><br><sub>The night job gives up on an uncollected hold</sub></td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt="">&nbsp;<b>Ready&nbsp;for&nbsp;pickup</b>&nbsp;7×</td><td valign="top" nowrap></td><td valign="top" nowrap></td><td valign="top" nowrap></td></tr></table>

<sub>Never moved Hold, in any state: Pay fine.</sub>

## ticket-passed

> **Must always hold:** One seat is never sold twice, no refund exceeds the charge, a paid ticket admits its buyer, and once the event is cancelled nobody is admitted and any paid ticket is owed a refund.

**20 scenarios the author wrote.** Follow a rail to the name at its end: that is one scenario. Scenarios share a rail until they differ. At a big dot the state changes to the one in bold and the rail takes its colour. At a small dot it stays; ‘quotes’ are what the step answered.

```mermaid
---
config:
  gitGraph:
    parallelCommits: true
    rotateCommitLabel: false
    showBranches: false
    mainBranchName: b0
    mainBranchOrder: 0
  themeCSS: ".commit-label-bkg{display:none}.tag-label-bkg,.tag-hole{display:none}.commit-label{transform:translateY(-35px);font-size:13px}.tag-label{font-size:12px!important}.arrow{stroke-width:5px!important}.commit-bullets circle:nth-of-type(1),.commit-bullets circle:nth-of-type(108){fill:#bf3989!important;stroke:#bf3989!important}.commit-bullets circle:nth-of-type(1),.commit-bullets circle:nth-of-type(3),.commit-bullets circle:nth-of-type(9),.commit-bullets circle:nth-of-type(18),.commit-bullets circle:nth-of-type(23),.commit-bullets circle:nth-of-type(26),.commit-bullets circle:nth-of-type(31),.commit-bullets circle:nth-of-type(34),.commit-bullets circle:nth-of-type(38),.commit-bullets circle:nth-of-type(47),.commit-bullets circle:nth-of-type(60),.commit-bullets circle:nth-of-type(63),.commit-bullets circle:nth-of-type(69),.commit-bullets circle:nth-of-type(73),.commit-bullets circle:nth-of-type(84),.commit-bullets circle:nth-of-type(87),.commit-bullets circle:nth-of-type(94),.commit-bullets circle:nth-of-type(97),.commit-bullets circle:nth-of-type(108),.commit-bullets circle:nth-of-type(111){r:8px}.commit-labels .tag-label:nth-of-type(1),.commit-labels .tag-label:nth-of-type(2),.commit-labels .tag-label:nth-of-type(3),.commit-labels .tag-label:nth-of-type(4),.commit-labels .tag-label:nth-of-type(5),.commit-labels .tag-label:nth-of-type(6),.commit-labels .tag-label:nth-of-type(7),.commit-labels .tag-label:nth-of-type(8),.commit-labels .tag-label:nth-of-type(9),.commit-labels .tag-label:nth-of-type(10),.commit-labels .tag-label:nth-of-type(11),.commit-labels .tag-label:nth-of-type(12),.commit-labels .tag-label:nth-of-type(13),.commit-labels .tag-label:nth-of-type(14),.commit-labels .tag-label:nth-of-type(15),.commit-labels .tag-label:nth-of-type(16),.commit-labels .tag-label:nth-of-type(17),.commit-labels .tag-label:nth-of-type(18),.commit-labels .tag-label:nth-of-type(19),.commit-labels .tag-label:nth-of-type(20),.commit-labels .tag-label:nth-of-type(21),.commit-labels .tag-label:nth-of-type(22),.commit-labels .tag-label:nth-of-type(23),.commit-labels .tag-label:nth-of-type(24),.commit-labels .tag-label:nth-of-type(25),.commit-labels .tag-label:nth-of-type(26),.commit-labels .tag-label:nth-of-type(27),.commit-labels .tag-label:nth-of-type(28){transform:translateY(-10px)}.commit-labels .tag-label:nth-of-type(1),.commit-labels .tag-label:nth-of-type(2),.commit-labels .tag-label:nth-of-type(4),.commit-labels .tag-label:nth-of-type(6),.commit-labels .tag-label:nth-of-type(7),.commit-labels .tag-label:nth-of-type(8),.commit-labels .tag-label:nth-of-type(9),.commit-labels .tag-label:nth-of-type(10),.commit-labels .tag-label:nth-of-type(11),.commit-labels .tag-label:nth-of-type(13),.commit-labels .tag-label:nth-of-type(15),.commit-labels .tag-label:nth-of-type(16),.commit-labels .tag-label:nth-of-type(17),.commit-labels .tag-label:nth-of-type(18),.commit-labels .tag-label:nth-of-type(20),.commit-labels .tag-label:nth-of-type(21),.commit-labels .tag-label:nth-of-type(22),.commit-labels .tag-label:nth-of-type(23),.commit-labels .tag-label:nth-of-type(26),.commit-labels .tag-label:nth-of-type(27){font-weight:700}.commit-arrows path:nth-of-type(1),.commit-arrows path:nth-of-type(2),.commit-arrows path:nth-of-type(95),.commit-arrows path:nth-of-type(96),.commit-arrows path:nth-of-type(108),.commit-arrows path:nth-of-type(109),.commit-arrows path:nth-of-type(110){stroke:#bf3989!important}.commit-bullets circle:nth-of-type(2),.commit-labels g:nth-of-type(2),.commit-bullets circle:nth-of-type(4),.commit-labels g:nth-of-type(4),.commit-bullets circle:nth-of-type(6),.commit-labels g:nth-of-type(6),.commit-bullets circle:nth-of-type(8),.commit-labels g:nth-of-type(8),.commit-bullets circle:nth-of-type(10),.commit-labels g:nth-of-type(10),.commit-arrows path:nth-of-type(11),.commit-bullets circle:nth-of-type(12),.commit-bullets circle:nth-of-type(13),.commit-labels g:nth-of-type(13),.commit-bullets circle:nth-of-type(15),.commit-labels g:nth-of-type(15),.commit-bullets circle:nth-of-type(17),.commit-labels g:nth-of-type(17),.commit-arrows path:nth-of-type(18),.commit-bullets circle:nth-of-type(19),.commit-bullets circle:nth-of-type(20),.commit-labels g:nth-of-type(20),.commit-bullets circle:nth-of-type(22),.commit-labels g:nth-of-type(22),.commit-arrows path:nth-of-type(23),.commit-bullets circle:nth-of-type(24),.commit-bullets circle:nth-of-type(25),.commit-labels g:nth-of-type(25),.commit-bullets circle:nth-of-type(27),.commit-bullets circle:nth-of-type(28),.commit-labels g:nth-of-type(28),.commit-bullets circle:nth-of-type(30),.commit-labels g:nth-of-type(30),.commit-bullets circle:nth-of-type(32),.commit-labels g:nth-of-type(32),.commit-bullets circle:nth-of-type(33),.commit-labels g:nth-of-type(33),.commit-bullets circle:nth-of-type(35),.commit-labels g:nth-of-type(35),.commit-bullets circle:nth-of-type(37),.commit-labels g:nth-of-type(37),.commit-bullets circle:nth-of-type(39),.commit-labels g:nth-of-type(39),.commit-arrows path:nth-of-type(40),.commit-bullets circle:nth-of-type(41),.commit-bullets circle:nth-of-type(42),.commit-labels g:nth-of-type(42),.commit-bullets circle:nth-of-type(44),.commit-labels g:nth-of-type(44),.commit-bullets circle:nth-of-type(46),.commit-labels g:nth-of-type(46),.commit-bullets circle:nth-of-type(48),.commit-arrows path:nth-of-type(49),.commit-bullets circle:nth-of-type(50),.commit-bullets circle:nth-of-type(51),.commit-labels g:nth-of-type(51),.commit-bullets circle:nth-of-type(53),.commit-labels g:nth-of-type(53),.commit-arrows path:nth-of-type(54),.commit-bullets circle:nth-of-type(55),.commit-bullets circle:nth-of-type(56),.commit-labels g:nth-of-type(56),.commit-bullets circle:nth-of-type(58),.commit-labels g:nth-of-type(58),.commit-bullets circle:nth-of-type(59),.commit-labels g:nth-of-type(59),.commit-arrows path:nth-of-type(60),.commit-bullets circle:nth-of-type(61),.commit-bullets circle:nth-of-type(62),.commit-labels g:nth-of-type(62),.commit-bullets circle:nth-of-type(64),.commit-labels g:nth-of-type(64),.commit-arrows path:nth-of-type(65),.commit-bullets circle:nth-of-type(66),.commit-bullets circle:nth-of-type(67),.commit-bullets circle:nth-of-type(68),.commit-labels g:nth-of-type(68),.commit-bullets circle:nth-of-type(70),.commit-labels g:nth-of-type(70),.commit-bullets circle:nth-of-type(72),.commit-labels g:nth-of-type(72),.commit-bullets circle:nth-of-type(74),.commit-labels g:nth-of-type(74),.commit-bullets circle:nth-of-type(76),.commit-arrows path:nth-of-type(77),.commit-bullets circle:nth-of-type(78),.commit-bullets circle:nth-of-type(79),.commit-labels g:nth-of-type(79),.commit-bullets circle:nth-of-type(81),.commit-labels g:nth-of-type(81),.commit-bullets circle:nth-of-type(83),.commit-labels g:nth-of-type(83),.commit-bullets circle:nth-of-type(85),.commit-labels g:nth-of-type(85),.commit-bullets circle:nth-of-type(86),.commit-labels g:nth-of-type(86),.commit-bullets circle:nth-of-type(88),.commit-labels g:nth-of-type(88),.commit-bullets circle:nth-of-type(89),.commit-labels g:nth-of-type(89),.commit-bullets circle:nth-of-type(91),.commit-labels g:nth-of-type(91),.commit-bullets circle:nth-of-type(93),.commit-labels g:nth-of-type(93),.commit-arrows path:nth-of-type(94),.commit-bullets circle:nth-of-type(95),.commit-bullets circle:nth-of-type(96),.commit-labels g:nth-of-type(96),.commit-bullets circle:nth-of-type(98),.commit-labels g:nth-of-type(98),.commit-bullets circle:nth-of-type(99),.commit-labels g:nth-of-type(99),.commit-bullets circle:nth-of-type(101),.commit-labels g:nth-of-type(101),.commit-arrows path:nth-of-type(102),.commit-bullets circle:nth-of-type(103),.commit-bullets circle:nth-of-type(104),.commit-labels g:nth-of-type(104),.commit-bullets circle:nth-of-type(106),.commit-bullets circle:nth-of-type(107),.commit-labels g:nth-of-type(107),.commit-bullets circle:nth-of-type(109),.commit-labels g:nth-of-type(109),.commit-bullets circle:nth-of-type(110),.commit-labels g:nth-of-type(110),.commit-bullets circle:nth-of-type(112),.commit-labels g:nth-of-type(112),.commit-arrows path:nth-of-type(113),.commit-bullets circle:nth-of-type(114){display:none}.commit-bullets circle:nth-of-type(3),.commit-bullets circle:nth-of-type(5),.commit-bullets circle:nth-of-type(7),.commit-bullets circle:nth-of-type(14),.commit-bullets circle:nth-of-type(16),.commit-bullets circle:nth-of-type(21),.commit-bullets circle:nth-of-type(34),.commit-bullets circle:nth-of-type(36),.commit-bullets circle:nth-of-type(69),.commit-bullets circle:nth-of-type(71),.commit-bullets circle:nth-of-type(80),.commit-bullets circle:nth-of-type(82),.commit-bullets circle:nth-of-type(87),.commit-bullets circle:nth-of-type(90),.commit-bullets circle:nth-of-type(92),.commit-bullets circle:nth-of-type(111),.commit-bullets circle:nth-of-type(113){fill:#9a6700!important;stroke:#9a6700!important}.commit-arrows path:nth-of-type(3),.commit-arrows path:nth-of-type(4),.commit-arrows path:nth-of-type(5),.commit-arrows path:nth-of-type(6),.commit-arrows path:nth-of-type(7),.commit-arrows path:nth-of-type(8),.commit-arrows path:nth-of-type(12),.commit-arrows path:nth-of-type(13),.commit-arrows path:nth-of-type(14),.commit-arrows path:nth-of-type(15),.commit-arrows path:nth-of-type(16),.commit-arrows path:nth-of-type(17),.commit-arrows path:nth-of-type(19),.commit-arrows path:nth-of-type(20),.commit-arrows path:nth-of-type(21),.commit-arrows path:nth-of-type(22),.commit-arrows path:nth-of-type(24),.commit-arrows path:nth-of-type(25),.commit-arrows path:nth-of-type(34),.commit-arrows path:nth-of-type(35),.commit-arrows path:nth-of-type(36),.commit-arrows path:nth-of-type(37),.commit-arrows path:nth-of-type(69),.commit-arrows path:nth-of-type(70),.commit-arrows path:nth-of-type(71),.commit-arrows path:nth-of-type(72),.commit-arrows path:nth-of-type(78),.commit-arrows path:nth-of-type(79),.commit-arrows path:nth-of-type(80),.commit-arrows path:nth-of-type(81),.commit-arrows path:nth-of-type(82),.commit-arrows path:nth-of-type(83),.commit-arrows path:nth-of-type(87),.commit-arrows path:nth-of-type(88),.commit-arrows path:nth-of-type(89),.commit-arrows path:nth-of-type(90),.commit-arrows path:nth-of-type(91),.commit-arrows path:nth-of-type(92),.commit-arrows path:nth-of-type(93),.commit-arrows path:nth-of-type(111),.commit-arrows path:nth-of-type(112){stroke:#9a6700!important}.commit-bullets circle:nth-of-type(5),.commit-bullets circle:nth-of-type(7),.commit-bullets circle:nth-of-type(11),.commit-bullets circle:nth-of-type(14),.commit-bullets circle:nth-of-type(16),.commit-bullets circle:nth-of-type(21),.commit-bullets circle:nth-of-type(29),.commit-bullets circle:nth-of-type(36),.commit-bullets circle:nth-of-type(40),.commit-bullets circle:nth-of-type(43),.commit-bullets circle:nth-of-type(45),.commit-bullets circle:nth-of-type(49),.commit-bullets circle:nth-of-type(52),.commit-bullets circle:nth-of-type(54),.commit-bullets circle:nth-of-type(57),.commit-bullets circle:nth-of-type(65),.commit-bullets circle:nth-of-type(71),.commit-bullets circle:nth-of-type(75),.commit-bullets circle:nth-of-type(77),.commit-bullets circle:nth-of-type(80),.commit-bullets circle:nth-of-type(82),.commit-bullets circle:nth-of-type(90),.commit-bullets circle:nth-of-type(92),.commit-bullets circle:nth-of-type(100),.commit-bullets circle:nth-of-type(102),.commit-bullets circle:nth-of-type(105),.commit-bullets circle:nth-of-type(113){r:4.5px}.commit-bullets circle:nth-of-type(9),.commit-bullets circle:nth-of-type(11),.commit-bullets circle:nth-of-type(23),.commit-bullets circle:nth-of-type(26),.commit-bullets circle:nth-of-type(29),.commit-bullets circle:nth-of-type(38),.commit-bullets circle:nth-of-type(40),.commit-bullets circle:nth-of-type(43),.commit-bullets circle:nth-of-type(45),.commit-bullets circle:nth-of-type(52),.commit-bullets circle:nth-of-type(54),.commit-bullets circle:nth-of-type(57),.commit-bullets circle:nth-of-type(73),.commit-bullets circle:nth-of-type(75),.commit-bullets circle:nth-of-type(77),.commit-bullets circle:nth-of-type(94){fill:#1b7c83!important;stroke:#1b7c83!important}.commit-arrows path:nth-of-type(9),.commit-arrows path:nth-of-type(10),.commit-arrows path:nth-of-type(26),.commit-arrows path:nth-of-type(27),.commit-arrows path:nth-of-type(28),.commit-arrows path:nth-of-type(29),.commit-arrows path:nth-of-type(30),.commit-arrows path:nth-of-type(38),.commit-arrows path:nth-of-type(39),.commit-arrows path:nth-of-type(41),.commit-arrows path:nth-of-type(42),.commit-arrows path:nth-of-type(43),.commit-arrows path:nth-of-type(44),.commit-arrows path:nth-of-type(45),.commit-arrows path:nth-of-type(46),.commit-arrows path:nth-of-type(50),.commit-arrows path:nth-of-type(51),.commit-arrows path:nth-of-type(52),.commit-arrows path:nth-of-type(53),.commit-arrows path:nth-of-type(55),.commit-arrows path:nth-of-type(56),.commit-arrows path:nth-of-type(57),.commit-arrows path:nth-of-type(58),.commit-arrows path:nth-of-type(59),.commit-arrows path:nth-of-type(61),.commit-arrows path:nth-of-type(62),.commit-arrows path:nth-of-type(73),.commit-arrows path:nth-of-type(74),.commit-arrows path:nth-of-type(75),.commit-arrows path:nth-of-type(76){stroke:#1b7c83!important}.commit-labels g:nth-of-type(12),.commit-labels g:nth-of-type(19),.commit-labels g:nth-of-type(24),.commit-labels g:nth-of-type(41),.commit-labels g:nth-of-type(50),.commit-labels g:nth-of-type(55),.commit-labels g:nth-of-type(61),.commit-labels g:nth-of-type(66),.commit-labels g:nth-of-type(78),.commit-labels g:nth-of-type(95),.commit-labels g:nth-of-type(103),.commit-labels g:nth-of-type(114){transform-box:fill-box;transform:translate(calc(50% + -32px),-20px)}.commit-labels g:nth-of-type(12) .commit-label-bkg,.commit-labels g:nth-of-type(19) .commit-label-bkg,.commit-labels g:nth-of-type(24) .commit-label-bkg,.commit-labels g:nth-of-type(27) .commit-label-bkg,.commit-labels g:nth-of-type(41) .commit-label-bkg,.commit-labels g:nth-of-type(48) .commit-label-bkg,.commit-labels g:nth-of-type(50) .commit-label-bkg,.commit-labels g:nth-of-type(55) .commit-label-bkg,.commit-labels g:nth-of-type(61) .commit-label-bkg,.commit-labels g:nth-of-type(66) .commit-label-bkg,.commit-labels g:nth-of-type(67) .commit-label-bkg,.commit-labels g:nth-of-type(76) .commit-label-bkg,.commit-labels g:nth-of-type(78) .commit-label-bkg,.commit-labels g:nth-of-type(95) .commit-label-bkg,.commit-labels g:nth-of-type(103) .commit-label-bkg,.commit-labels g:nth-of-type(106) .commit-label-bkg,.commit-labels g:nth-of-type(114) .commit-label-bkg{display:inline!important;fill:#8c959f!important;opacity:.28!important;rx:9px;height:18px}.commit-labels g:nth-of-type(12) .commit-label,.commit-labels g:nth-of-type(19) .commit-label,.commit-labels g:nth-of-type(24) .commit-label,.commit-labels g:nth-of-type(27) .commit-label,.commit-labels g:nth-of-type(41) .commit-label,.commit-labels g:nth-of-type(48) .commit-label,.commit-labels g:nth-of-type(50) .commit-label,.commit-labels g:nth-of-type(55) .commit-label,.commit-labels g:nth-of-type(61) .commit-label,.commit-labels g:nth-of-type(66) .commit-label,.commit-labels g:nth-of-type(67) .commit-label,.commit-labels g:nth-of-type(76) .commit-label,.commit-labels g:nth-of-type(78) .commit-label,.commit-labels g:nth-of-type(95) .commit-label,.commit-labels g:nth-of-type(103) .commit-label,.commit-labels g:nth-of-type(106) .commit-label,.commit-labels g:nth-of-type(114) .commit-label{transform:translateY(1px)!important;font-style:italic}.commit-bullets circle:nth-of-type(18),.commit-bullets circle:nth-of-type(31),.commit-bullets circle:nth-of-type(47),.commit-bullets circle:nth-of-type(49),.commit-bullets circle:nth-of-type(60),.commit-bullets circle:nth-of-type(63),.commit-bullets circle:nth-of-type(65){fill:#2f6fdb!important;stroke:#2f6fdb!important}.commit-labels g:nth-of-type(27),.commit-labels g:nth-of-type(106){transform-box:fill-box;transform:translate(calc(50% + 2px),-20px)}.commit-arrows path:nth-of-type(31),.commit-arrows path:nth-of-type(32),.commit-arrows path:nth-of-type(33),.commit-arrows path:nth-of-type(47),.commit-arrows path:nth-of-type(48),.commit-arrows path:nth-of-type(63),.commit-arrows path:nth-of-type(64),.commit-arrows path:nth-of-type(66),.commit-arrows path:nth-of-type(67),.commit-arrows path:nth-of-type(68){stroke:#2f6fdb!important}.commit-labels g:nth-of-type(48),.commit-labels g:nth-of-type(67),.commit-labels g:nth-of-type(76){transform-box:fill-box;transform:translate(calc(50% + -36px),-3px)}.commit-bullets circle:nth-of-type(84){fill:#6e7781!important;stroke:#6e7781!important}.commit-arrows path:nth-of-type(84),.commit-arrows path:nth-of-type(85),.commit-arrows path:nth-of-type(86){stroke:#6e7781!important}.commit-bullets circle:nth-of-type(97),.commit-bullets circle:nth-of-type(100),.commit-bullets circle:nth-of-type(102),.commit-bullets circle:nth-of-type(105){fill:#8250df!important;stroke:#8250df!important}.commit-arrows path:nth-of-type(97),.commit-arrows path:nth-of-type(98),.commit-arrows path:nth-of-type(99),.commit-arrows path:nth-of-type(100),.commit-arrows path:nth-of-type(101),.commit-arrows path:nth-of-type(103),.commit-arrows path:nth-of-type(104),.commit-arrows path:nth-of-type(105),.commit-arrows path:nth-of-type(106),.commit-arrows path:nth-of-type(107){stroke:#8250df!important}"
---
gitGraph LR:
  commit id: "Start" tag: "Sales open"
  branch b3 order: 3
  commit id: "."
  commit id: "Reserve" tag: "Awaiting payment"
  branch b4 order: 4
  commit id: ". "
  commit id: "Capture"
  branch b11 order: 11
  commit id: ".  "
  commit id: "Close event" tag: "Event closed: yes"
  commit id: ".   "
  commit id: "Report paid" tag: "Succeeded"
  commit id: ".    "
  commit id: "Report paid "
  commit id: "Late payment"
  checkout b4
  branch b12 order: 12
  commit id: ".     "
  commit id: "Refund"
  commit id: ".      "
  commit id: "Report refund" tag: "Refund heard: All"
  commit id: ".       "
  commit id: "Report paid  " tag: "Refunded"
  commit id: "Refund first"
  checkout b4
  branch b13 order: 13
  commit id: ".        "
  commit id: "Replace seller"
  commit id: ".         "
  commit id: "Report paid   " tag: "Succeeded"
  commit id: "Seller changed"
  checkout b4
  commit id: ".          "
  commit id: "Report paid    " tag: "Succeeded"
  branch b6 order: 6
  commit id: "Quoted processing · Zero processing"
  checkout b4
  branch b7 order: 7
  commit id: ".           "
  commit id: "Refund "
  branch b8 order: 8
  commit id: ".            "
  commit id: "Report refund " tag: "Refunded"
  commit id: ".             "
  commit id: ".              "
  commit id: "Reserve " tag: "Awaiting payment"
  commit id: ".               "
  commit id: "Capture "
  commit id: ".                "
  commit id: "Report paid     " tag: "Succeeded"
  commit id: ".                 "
  commit id: "Report refund  "
  commit id: "Buy again"
  checkout b7
  commit id: ".                  "
  commit id: "Report refund   " tag: "Refund heard: Part"
  commit id: ".                   "
  commit id: "Refund  "
  commit id: ".                    "
  commit id: "Report refund    " tag: "Refunded"
  commit id: "Penny left"
  commit id: "Report refund     "
  commit id: "Split refund"
  checkout b4
  branch b9 order: 9
  commit id: ".                     "
  commit id: "Report paid      " tag: "Attendee: yes"
  commit id: ".                      "
  commit id: "Report paid       "
  commit id: "Repair"
  checkout b4
  branch b10 order: 10
  commit id: ".                       "
  commit id: "Replace seller "
  commit id: ".                        "
  commit id: ".                         "
  commit id: "Return ticket" tag: "Refunded"
  commit id: "Refund after relink"
  checkout b4
  commit id: ".                          "
  commit id: "Return ticket " tag: "Refunded"
  branch b5 order: 5
  commit id: ".                           "
  commit id: "Return ticket  "
  commit id: "Refund control"
  checkout b4
  commit id: "Discounted checkout"
  commit id: ".                            "
  commit id: "Reserve  " tag: "Awaiting payment"
  commit id: ".                             "
  commit id: "Capture  "
  commit id: ".                              "
  commit id: "Report paid        " tag: "Succeeded"
  commit id: ".                               "
  commit id: "Return ticket   "
  commit id: "Changed price"
  commit id: "Report paid         "
  commit id: "Return and rebuy"
  checkout b3
  commit id: ".                                "
  commit id: "Reserve   " tag: "‘Sold out’"
  commit id: ".                                 "
  commit id: "Expire"
  commit id: ".                                  "
  commit id: "Report expiry" tag: "Cancelled"
  commit id: ".                                   "
  commit id: ".                                    "
  commit id: "Reserve    " tag: "Awaiting payment"
  commit id: ".                                     "
  commit id: ".                                      "
  commit id: "Report expiry "
  commit id: ".                                       "
  commit id: "Capture   "
  commit id: ".                                        "
  commit id: "Report paid          " tag: "Succeeded"
  commit id: "Last seat"
  checkout b0
  commit id: ".                                         "
  commit id: "Account update" tag: "On hold"
  branch b2 order: 2
  commit id: ".                                          "
  commit id: ".                                           "
  commit id: "Old authorization"
  commit id: ".                                            "
  commit id: "Reserve     " tag: "‘Blocked’"
  commit id: "Review blocks sales · Incomplete onboarding"
  checkout b0
  commit id: ".                                             "
  commit id: "Reserve      " tag: "‘Blocked’"
  branch b1 order: 1
  commit id: "Review held · Onboarding held"
  checkout b0
  commit id: ".                                              "
  commit id: "Account update " tag: "Open"
  commit id: ".                                               "
  commit id: ".                                                "
  commit id: "Reserve       " tag: "Awaiting payment"
  commit id: ".                                                 "
  commit id: "Resume" tag: "‘Resumed’"
  commit id: "Genuine recovery"
```

All **64 histories generated** from seed 17 passed too.

<details>
<summary>The same scenarios step by step, with their arguments</summary>

Usual arguments, left out below: **Reserve** id `0` · **Reserve** terms `[{ discount: 0, listPrice: 500, processing: 46, rateBps: 1500 }]` · **Report paid** intent `no` · **Report paid** offline `no` · **Refund** amount `546` · **Report refund** amount `546` · **Report refund** full refund `yes` · **Report refund** reverse pair `yes` · **Account update** eligibility `Under review`.

| Scenario | Steps |
| :-- | :-- |
| Last seat | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Reserve (id `1`) → ‘Sold out’ &ensp;<sub>3</sub>&nbsp;Expire &ensp;<sub>4</sub>&nbsp;Report&nbsp;expiry → **Cancelled** &ensp;<sub>5</sub>&nbsp;Reserve (id `1`) → **Awaiting payment** &ensp;<sub>6</sub>&nbsp;Report&nbsp;expiry &ensp;<sub>7</sub>&nbsp;Capture &ensp;<sub>8</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes |
| Repair | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid (intent `yes`, offline `yes`) → **Succeeded**, Let in yes, Mails sent 1 &ensp;<sub>4</sub>&nbsp;Report&nbsp;paid → Attendee yes &ensp;<sub>5</sub>&nbsp;Report&nbsp;paid (intent `yes`) |
| Late payment | <sub>1</sub>&nbsp;Reserve (id `1`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Close&nbsp;event → Event closed yes &ensp;<sub>4</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Refund owed yes &ensp;<sub>5</sub>&nbsp;Report&nbsp;paid (intent `yes`) |
| Refund first | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Refund &ensp;<sub>4</sub>&nbsp;Report&nbsp;refund → Refund heard all &ensp;<sub>5</sub>&nbsp;Report&nbsp;paid → **Refunded** |
| Split refund | <sub>1</sub>&nbsp;Reserve (id `1`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Refund (amount `200`) &ensp;<sub>5</sub>&nbsp;Report&nbsp;refund (amount `200`, full refund `no`, reverse pair `no`) → Refund heard part &ensp;<sub>6</sub>&nbsp;Refund (amount `346`) &ensp;<sub>7</sub>&nbsp;Report&nbsp;refund → **Refunded**, Let in no, Refund heard all &ensp;<sub>8</sub>&nbsp;Report&nbsp;refund (amount `200`, full refund `no`, reverse pair `no`) |
| Buy again | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Refund &ensp;<sub>5</sub>&nbsp;Report&nbsp;refund (reverse pair `no`) → **Refunded**, Let in no, Refund heard all &ensp;<sub>6</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>7</sub>&nbsp;Capture &ensp;<sub>8</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1 &ensp;<sub>9</sub>&nbsp;Report&nbsp;refund |
| Review blocks sales | <sub>1</sub>&nbsp;Account&nbsp;update → **On hold** &ensp;<sub>2</sub>&nbsp;Old&nbsp;authorization &ensp;<sub>3</sub>&nbsp;Reserve → ‘Blocked’ |
| Incomplete onboarding | <sub>1</sub>&nbsp;Account&nbsp;update (eligibility `Pending`) → **On hold** &ensp;<sub>2</sub>&nbsp;Old&nbsp;authorization &ensp;<sub>3</sub>&nbsp;Reserve (id `1`) → ‘Blocked’ |
| Genuine recovery | <sub>1</sub>&nbsp;Account&nbsp;update (eligibility `Rejected`) → **On hold** &ensp;<sub>2</sub>&nbsp;Reserve → ‘Blocked’ &ensp;<sub>3</sub>&nbsp;Account&nbsp;update (eligibility `Authorized`) → **Open** &ensp;<sub>4</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>5</sub>&nbsp;Resume → ‘Resumed’ |
| Seller changed | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Replace&nbsp;seller &ensp;<sub>4</sub>&nbsp;Report&nbsp;paid (intent `yes`) → **Succeeded**, Let in yes, Mails sent 1, Attendee yes |
| Refund control | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Return&nbsp;ticket → **Refunded**, Let in no &ensp;<sub>5</sub>&nbsp;Return&nbsp;ticket |
| Refund after relink | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Replace&nbsp;seller &ensp;<sub>5</sub>&nbsp;Return&nbsp;ticket → **Refunded**, Let in no |
| Return and rebuy | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Return&nbsp;ticket → **Refunded**, Let in no &ensp;<sub>5</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>6</sub>&nbsp;Capture &ensp;<sub>7</sub>&nbsp;Report&nbsp;paid (intent `yes`) → **Succeeded**, Let in yes, Mails sent 1 &ensp;<sub>8</sub>&nbsp;Return&nbsp;ticket &ensp;<sub>9</sub>&nbsp;Report&nbsp;paid |
| Review held | <sub>1</sub>&nbsp;Account&nbsp;update → **On hold** &ensp;<sub>2</sub>&nbsp;Reserve → ‘Blocked’ |
| Onboarding held | <sub>1</sub>&nbsp;Account&nbsp;update (eligibility `Pending`) → **On hold** &ensp;<sub>2</sub>&nbsp;Reserve (id `1`) → ‘Blocked’ |
| Discounted checkout | <sub>1</sub>&nbsp;Reserve (terms `[{ discount: 100, listPrice: 501, processing: 43, rateBps: 250 }]`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Return&nbsp;ticket → **Refunded**, Let in no |
| Quoted processing | <sub>1</sub>&nbsp;Reserve (id `1`, terms `[{ discount: 0, listPrice: 50, processing: 32, rateBps: 1500 }]`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid (intent `yes`) → **Succeeded**, Let in yes, Mails sent 1, Attendee yes |
| Zero processing | <sub>1</sub>&nbsp;Reserve (id `1`, terms `[{ discount: 0, listPrice: 50, processing: 0, rateBps: 1500 }]`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid (intent `yes`) → **Succeeded**, Let in yes, Mails sent 1, Attendee yes |
| Penny left | <sub>1</sub>&nbsp;Reserve (terms `[{ discount: 100, listPrice: 501, processing: 43, rateBps: 250 }]`) → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Refund (amount `446`) &ensp;<sub>5</sub>&nbsp;Report&nbsp;refund (amount `446`, full refund `no`) → Refund heard part &ensp;<sub>6</sub>&nbsp;Refund (amount `1`) &ensp;<sub>7</sub>&nbsp;Report&nbsp;refund (amount `447`, reverse pair `no`) → **Refunded**, Let in no, Refund heard all |
| Changed price | <sub>1</sub>&nbsp;Reserve → **Awaiting payment** &ensp;<sub>2</sub>&nbsp;Capture &ensp;<sub>3</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1, Attendee yes &ensp;<sub>4</sub>&nbsp;Return&nbsp;ticket → **Refunded**, Let in no &ensp;<sub>5</sub>&nbsp;Reserve (terms `[{ discount: 100, listPrice: 501, processing: 43, rateBps: 250 }]`) → **Awaiting payment** &ensp;<sub>6</sub>&nbsp;Capture &ensp;<sub>7</sub>&nbsp;Report&nbsp;paid → **Succeeded**, Let in yes, Mails sent 1 &ensp;<sub>8</sub>&nbsp;Return&nbsp;ticket |

</details>

> **Must always hold:** One seat is never sold twice, no refund exceeds the charge, a paid ticket admits its buyer, and once the event is cancelled nobody is admitted and any paid ticket is owed a refund.

**How the model reacts, over 84 histories.** Read across: a full block **moved** to the state it names, a thin line **stayed**, and × counts how often. An empty cell is a step no history took there; the receipt cannot say whether the model allows it.

<table><tr><th align="left">When <b>Ticket</b> is</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt="">&nbsp;Awaiting&nbsp;payment</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="14" alt="">&nbsp;Cancelled</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="14" alt="">&nbsp;Succeeded</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;Refunded</th></tr><tr><td><b>Reserve</b><br><sub>Request a seat</sub></td><td colspan="4">starts a new one: <img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="14" alt=""> <b>Awaiting payment</b></td></tr><tr><td><b>Report&nbsp;expiry</b><br><sub>Deliver expiry</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="14" alt="">&nbsp;<b>Cancelled</b>&nbsp;36×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/1.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;83×</td><td valign="top" nowrap></td><td valign="top" nowrap></td></tr><tr><td><b>Report&nbsp;paid</b><br><sub>Deliver success through either Stripe route</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="14" alt="">&nbsp;<b>Succeeded</b>&nbsp;42×<br><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;<b>Refunded</b>&nbsp;3×<br><sub>if refund heard: all</sub></td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;60×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;18×</td></tr><tr><td><b>Report&nbsp;refund</b><br><sub>Deliver a refund and its charge snapshot</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/0.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;6×</td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;<b>Refunded</b>&nbsp;7×<br><sub>if full refund</sub><br><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/2.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;6×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;13×</td></tr><tr><td><b>Return&nbsp;ticket</b><br><sub>Buyer requests a refund inside the app</sub></td><td valign="top" nowrap></td><td valign="top" nowrap></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="14" alt="">&nbsp;<b>Refunded</b>&nbsp;9×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/3.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;6×</td></tr></table>

<sub>Never moved Ticket, in any state: Expire, Capture, Close event, Refund, Resume, Replace seller.</sub>

<table><tr><th align="left">When <b>Sales</b> is</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="14" alt="">&nbsp;Open</th><th align="left" valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/5.svg" width="14" height="14" alt="">&nbsp;On&nbsp;hold</th></tr><tr><td><b>Account&nbsp;update</b><br><sub>Observe current seller eligibility</sub></td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/5.svg" width="14" height="14" alt="">&nbsp;<b>On&nbsp;hold</b>&nbsp;37×<br><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;10×</td><td valign="top" nowrap><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/4.svg" width="14" height="14" alt="">&nbsp;<b>Open</b>&nbsp;17×<br><sub>if eligibility: authorized</sub><br><img src="https://raw.githubusercontent.com/gigaverse-app/pytest-quint-connect/lab/opus/docs/assets/tone/5.svg" width="14" height="4" alt="">&nbsp;stays&nbsp;58×</td></tr></table>

<sub>Never moved Sales, in any state: Reserve, Expire, Report expiry, Capture, Report paid, Close event, Refund, Report refund, Old authorization, Resume, Replace seller, Return ticket.</sub>

