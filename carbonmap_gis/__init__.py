# -*- coding: utf-8 -*-
"""CARBONMAP GIS - QGIS plugin entry point."""


def classFactory(iface):  # noqa: N802 - QGIS API
    from .plugin import CarbonMapPlugin

    return CarbonMapPlugin(iface)
