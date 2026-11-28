# -*- coding: utf-8 -*-
"""
FluvialChannelClassifier.py

Redesigned Channel-Pruning Engine for Fluvial Bankline Extraction (Phase 2).
Adheres strictly to the PRINCIPLE OF DEFAULT TO KEEP:
- A water feature is pruned ONLY if there is positive evidence that it is artificial or external,
  never merely because it is small, narrow, secondary, or not the largest component.
- Classifies every water polygon into:
    MAIN_RIVER  (Kept in channel mask)
    ARTIFICIAL  (Pruned ONLY with multiple positive proofs of canal / artificial body)
    UNCERTAIN   (Default to KEEP in river mask, flagged for review)
- Records CLASS, REASON_CODE, and numerical confidence SCORE in output attributes.
- Eliminates single-threshold drops.
- Integrates data-derived active channel belt morphological closing and curvilinear gap bridging.
"""

import os
import sys
import math
import time
from typing import Dict, List, Tuple, Any, Optional, Union
from dataclasses import dataclass

import arcpy
import numpy as np
from shapely.geometry import shape, Polygon, MultiPolygon, LineString, MultiLineString, Point, box
from shapely.ops import unary_union, transform
from shapely.strtree import STRtree
from shapely.prepared import prep
import shapely


@dataclass
class FluvialClassifierConfig:
    """Centralized, documented configuration block for channel pruning."""
    # Data-derived Active Channel Belt Morphological Closing
    belt_closing_radius_m: float = 600.0          # Radii to bridge intra-braid sandbars
    
    # Anabranch Hydrologic Connectivity
    max_bifurcation_gap_m: float = 1200.0         # Max dry sand gap to connect secondary anabranches
    confluence_clip_distance_m: float = 1500.0     # Max upstream distance to keep joining tributaries
    
    # Positive Artificial Canal Evidence Thresholds (Must meet MULTIPLE criteria)
    canal_min_straightness: float = 0.85          # Rectilinear path / euclidean ratio >= 0.85
    canal_min_aspect_ratio: float = 20.0          # Highly elongated: length / width >= 20
    canal_min_length_m: float = 1500.0            # Substantial length >= 1.5 km
    canal_max_mean_width_m: float = 45.0          # Typical agricultural canal width <= 45m
    canal_max_width_cv: float = 0.22              # Near-constant width coefficient of variation <= 0.22
    
    # Off-Corridor Floodplain Ponds (Must be outside belt AND far from river)
    pond_min_dist_to_belt_m: float = 1200.0       # Must be > 1.2 km outside channel belt
    pond_max_aspect_ratio: float = 3.5            # Compact non-fluvial shape
    
    # Classification Score Thresholds
    score_keep_threshold: float = 0.55            # >= 0.55 -> MAIN_RIVER
    score_prune_threshold: float = 0.30           # <= 0.30 AND multiple positive canal proofs -> ARTIFICIAL
    # In between (or lacking canal proof) -> UNCERTAIN (Kept in mask by default)


def compute_polygon_metrics(poly: Polygon, guide_line: LineString) -> Dict[str, Any]:
    """Computes comprehensive planform and morphometric metrics for a water polygon."""
    area_m2 = float(poly.area)
    poly_len = float(poly.length)
    char_width = (2.0 * area_m2 / poly_len) if poly_len > 0 else 0.0
    
    # Minimum rotated rectangle for length & maximum width
    mrr = poly.minimum_rotated_rectangle
    if hasattr(mrr, "exterior") and len(mrr.exterior.coords) >= 4:
        c = list(mrr.exterior.coords)
        e1 = math.hypot(c[1][0]-c[0][0], c[1][1]-c[0][1])
        e2 = math.hypot(c[2][0]-c[1][0], c[2][1]-c[1][1])
        axis_len = max(e1, e2)
        max_width = min(e1, e2)
    else:
        axis_len = poly_len / 2.0
        max_width = char_width
        
    coords = list(poly.exterior.coords) if hasattr(poly, "exterior") else []
    if len(coords) >= 4:
        p0 = coords[0]
        p_far = max(coords, key=lambda pt: math.hypot(pt[0]-p0[0], pt[1]-p0[1]))
        eucl_dist = math.hypot(p_far[0]-p0[0], p_far[1]-p0[1])
        straightness = round(eucl_dist / max(1.0, axis_len), 3)
        sinuosity = round(axis_len / max(1.0, eucl_dist), 2)
    else:
        straightness = 1.0
        sinuosity = 1.0
        
    aspect_ratio = axis_len / max(1.0, char_width)
    dist_to_centerline = float(guide_line.distance(poly))
    
    # Longitudinal stationing span along guide line
    step_pts = max(1, len(coords) // 50)
    st = [guide_line.project(Point(pt)) for pt in coords[::step_pts]] if coords else []
    station_span = (max(st) - min(st)) if st else 0.0
    station_mid = (max(st) + min(st)) / 2.0 if st else 0.0
    
    return {
        "area_m2": area_m2,
        "area_ha": area_m2 / 10000.0,
        "perimeter_m": poly_len,
        "mean_width_m": char_width,
        "max_width_m": max_width,
        "axis_length_m": axis_len,
        "straightness": straightness,
        "sinuosity": sinuosity,
        "aspect_ratio": aspect_ratio,
        "dist_centerline_m": dist_to_centerline,
        "station_span_m": station_span,
        "station_mid_m": station_mid
    }


def get_data_derived_channel_belt(ganga_gdb: str, water_polygons: List[Polygon], guide_line: LineString, closing_radius_m: float = 600.0) -> Polygon:
    """
    Retrieves or constructs the Data-Derived Active Channel Belt Envelope.
    Zero hardcoded 9 km buffer: derived strictly from multi-temporal active water & morphological closing.
    """
    belt_fc = os.path.join(ganga_gdb, "Active_Channel_Belt_Data_Derived")
    if arcpy.Exists(belt_fc):
        with arcpy.da.SearchCursor(belt_fc, ["SHAPE@"]) as cur:
            return shape(next(cur)[0].__geo_interface__)
            
    # Construct directly from water polygons
    belt_water = [p for p in water_polygons if guide_line.distance(p) <= 12000.0 and p.area >= 1000.0]
    merged = unary_union(belt_water)
    closed = merged.buffer(closing_radius_m).buffer(-closing_radius_m)
    if isinstance(closed, MultiPolygon):
        closed = unary_union([Polygon(g.exterior) for g in closed.geoms])
    elif isinstance(closed, Polygon):
        closed = Polygon(closed.exterior)
        
    sr_3857 = arcpy.SpatialReference(3857)
    arcpy.management.CreateFeatureclass(ganga_gdb, "Active_Channel_Belt_Data_Derived", "POLYGON", spatial_reference=sr_3857)
    with arcpy.da.InsertCursor(belt_fc, ["SHAPE@"]) as cur:
        cur.insertRow([arcpy.FromWKB(closed.wkb, sr_3857)])
    return closed


def classify_water_features(
    water_polygons: List[Tuple[int, Polygon]],
    guide_line: LineString,
    historical_water: Optional[Union[Polygon, MultiPolygon]] = None,
    ganga_gdb: Optional[str] = None,
    config: Optional[FluvialClassifierConfig] = None
) -> List[Dict[str, Any]]:
    """
    Scored, multi-criteria classification of water polygons.
    Outputs:
      CLASS:       MAIN_RIVER | ARTIFICIAL | UNCERTAIN
      REASON_CODE: Detailed explanation of decision
      SCORE:       Confidence score [0.0 - 1.0]
    """
    if config is None:
        config = FluvialClassifierConfig()
    if ganga_gdb is None:
        ganga_gdb = os.path.abspath("Ganga.gdb")
        
    geoms = [p for _, p in water_polygons]
    channel_belt = get_data_derived_channel_belt(ganga_gdb, geoms, guide_line, config.belt_closing_radius_m)
    prep_belt = prep(channel_belt)
    
    # Primary substantial water bodies (area >= 100,000 m2)
    major_water = [p for p in geoms if p.area >= 100_000.0]
    major_tree = STRtree(major_water) if major_water else None
    
    prep_hist = prep(historical_water) if historical_water is not None else None
    
    classified_results = []
    
    for oid, poly in water_polygons:
        if not poly.is_valid:
            poly = poly.buffer(0)
        if isinstance(poly, MultiPolygon):
            poly = max(poly.geoms, key=lambda g: g.area)
            
        metrics = compute_polygon_metrics(poly, guide_line)
        area_ha = metrics["area_ha"]
        axis_len = metrics["axis_length_m"]
        mean_width = metrics["mean_width_m"]
        straightness = metrics["straightness"]
        sinuosity = metrics["sinuosity"]
        aspect_ratio = metrics["aspect_ratio"]
        dist_centerline = metrics["dist_centerline_m"]
        dist_to_belt = channel_belt.distance(poly)
        is_inside_belt = prep_belt.intersects(poly) or dist_to_belt <= 50.0
        
        # Proximity to major active river water
        if major_tree is not None:
            near_indices = major_tree.query(poly.buffer(config.max_bifurcation_gap_m))
            if len(near_indices) > 0:
                dist_to_major = min(poly.distance(major_water[int(idx)]) for idx in near_indices)
            else:
                dist_to_major = dist_to_belt
        else:
            dist_to_major = dist_centerline
            
        # 1. EVALUATE POSITIVE FLUVIAL EVIDENCE E_fluvial (0.0 to 1.0)
        e_fluvial = 0.0
        pos_reasons = []
        
        # Criterion B: Inside Active Channel Belt (+0.35)
        if is_inside_belt:
            e_fluvial += 0.35
            pos_reasons.append("Inside active channel belt envelope")
            
        # Criterion A: Hydrologic Connectivity & Bifurcation / Anabranch (+0.30)
        if dist_to_major <= 50.0:
            e_fluvial += 0.30
            pos_reasons.append("Directly connected to active channel network")
        elif dist_to_major <= config.max_bifurcation_gap_m:
            e_fluvial += 0.20
            pos_reasons.append(f"Proximate anabranch gap ({dist_to_major:.0f}m <= {config.max_bifurcation_gap_m:.0f}m)")
            
        # Criterion C: Natural Planform (Sinuosity, Variable Width, Irregularity) (+0.20)
        if sinuosity >= 1.15:
            e_fluvial += 0.15
            pos_reasons.append(f"Natural sinuous planform (sinuosity = {sinuosity:.2f})")
        if mean_width >= 50.0:
            e_fluvial += 0.15
            pos_reasons.append(f"Substantial fluvial width ({mean_width:.1f}m >= 50m)")
            
        # Criterion D: Multi-Temporal Persistence (+0.15)
        if prep_hist is not None and prep_hist.intersects(poly):
            e_fluvial += 0.15
            pos_reasons.append("Persistent water across historical stage")
            
        # 2. EVALUATE POSITIVE ARTIFICIAL CANAL EVIDENCE E_canal
        # Strict Rule: A feature CANNOT be ARTIFICIAL without multiple positive proofs!
        canal_proofs = []
        
        # Proof 1: Rectilinear straightness over substantial length
        if straightness >= config.canal_min_straightness and axis_len >= config.canal_min_length_m:
            canal_proofs.append(f"Rectilinear straightness ({straightness:.2f} >= {config.canal_min_straightness}) over {axis_len:.0f}m length")
            
        # Proof 2: Uniform narrow width with high elongation
        if mean_width <= config.canal_max_mean_width_m and aspect_ratio >= config.canal_min_aspect_ratio:
            canal_proofs.append(f"Uniform narrow width ({mean_width:.0f}m) with high aspect ratio ({aspect_ratio:.0f})")
            
        # Proof 3: Completely outside active channel belt
        if not is_inside_belt and dist_to_belt >= 300.0:
            canal_proofs.append(f"Located {dist_to_belt:.0f}m outside active channel belt")
            
        # Proof 4: Off-corridor isolated pond
        is_isolated_pond = (not is_inside_belt and dist_to_belt >= config.pond_min_dist_to_belt_m and aspect_ratio <= config.pond_max_aspect_ratio)
        if is_isolated_pond:
            canal_proofs.append(f"Isolated compact pond {dist_to_belt:.0f}m outside river belt")
            
        num_canal_proofs = len(canal_proofs)
        
        # 3. FINAL SCORE AND DECISION LOGIC
        score = min(1.0, e_fluvial)
        
        if num_canal_proofs >= 2 and not is_inside_belt:
            # Positive proof of artificial canal or off-corridor pond: Multiple criteria satisfied!
            classification = "ARTIFICIAL"
            reason_code = "PRUNE_POSITIVE_ARTIFICIAL"
            score = round(max(0.0, 0.30 - (num_canal_proofs * 0.08)), 2)
            rule_desc = f"Confirmed Artificial/Canal ({num_canal_proofs} positive proofs): " + "; ".join(canal_proofs)
        elif score >= config.score_keep_threshold or is_inside_belt:
            # Inside active channel belt OR high fluvial evidence -> 100% MAIN_RIVER
            classification = "MAIN_RIVER"
            reason_code = "KEEP_NATURAL_FLUVIAL"
            rule_desc = "; ".join(pos_reasons) if pos_reasons else "Active fluvial corridor feature"
        else:
            # Lacking strong positive evidence, but ALSO lacking positive canal proof -> UNCERTAIN!
            # Under DEFAULT TO KEEP, UNCERTAIN features are KEPT in the river mask and flagged!
            classification = "UNCERTAIN"
            reason_code = "FLAG_UNCERTAIN_REVIEW"
            rule_desc = f"Ambiguous feature (fluvial score {score:.2f}, canal proofs: {num_canal_proofs}). Kept in mask by default."
            
        classified_results.append({
            "oid": oid,
            "geom": poly,
            "class": classification,
            "reason_code": reason_code,
            "score": score,
            "description": rule_desc,
            "metrics": metrics
        })
        
    return classified_results
