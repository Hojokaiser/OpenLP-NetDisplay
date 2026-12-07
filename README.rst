OpenLP NetDisplay (unofficial fork)
===================================

This is an **unofficial fork** of `OpenLP <https://openlp.org/>`_, based on OpenLP's ``master`` branch (Qt 6). It is
not made or supported by the OpenLP team. Use the official OpenLP for anything the fork does not add.

What it adds:

* **Network displays:** TVs, receiver apps and networked projectors on the local network are found automatically and
  can be chosen as the display, so a laptop with one screen can project without a second monitor or a cable. Several
  rooms at once (church, mothers' room, entrance) all show the live output.
* **Tablet controller** at ``http://<computer>:4316/tablet/``.

See `NETWORK_DISPLAYS.md <NETWORK_DISPLAYS.md>`_ for how it works, the settings, the limits and the receiver protocol.
The work is on the ``feature/network-displays`` branch; ``master`` follows OpenLP's ``master``.

Running from source (Windows)::

    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -e ".[test]"
    .venv\Scripts\python run_openlp.py

Then open ``http://<this computer>:4318/`` full screen in a TV's browser.

OpenLP is free software under the GNU General Public License v3 or later, and so is this fork.

----

OpenLP
======

You're probably reading this because you've just downloaded the source code for
OpenLP. If you are looking for the installer file, please go to the download
page on the web site:

    https://openlp.org/#download

If you're looking for how to contribute to OpenLP, then please look at the
OpenLP wiki:

    https://wiki.openlp.org/

Thanks for downloading OpenLP!
