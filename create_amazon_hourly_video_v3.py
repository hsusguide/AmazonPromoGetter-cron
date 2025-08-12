#!/usr/bin/env python3
import os
import json
import requests
import mysql.connector
import time
from PIL import Image, ImageDraw, ImageFont, ImageOps
from dotenv import load_dotenv
from datetime import datetime
from pathlib import Path
from io import BytesIO
from typing import Any, Dict, List, cast, Optional, Union
import textwrap
import math
import sys
import argparse
import subprocess
import random

# --- Google Drive API Imports ---
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

# ------------------------
# Patch for newer Pillow (remove PIL.Image.ANTIALIAS errors)
# Pillow >= 10 removed Image.ANTIALIAS; MoviePy’s resize calls it internally.
# We assign via setattr + type-ignore so Pylance doesn’t complain:
try:
    from PIL import Image as _PILImage
    if not hasattr(_PILImage, "ANTIALIAS"):
        # noqa: type: ignore[attr-defined]
        setattr(_PILImage, "ANTIALIAS", _PILImage.Resampling.LANCZOS)
except ImportError:
    pass
# ------------------------

# --- MoviePy Imports ---
# These need to be here after the Pillow patch
from moviepy.editor import ImageClip, concatenate_videoclips, AudioFileClip

# ------------------------
# ✅ PHASE 1: DATABASE CONNECTION & CONFIGURATION
# ------------------------
load_dotenv()

# --- Database Config ---
remote_port_str = os.getenv("REMOTE_PORT")
if remote_port_str is None:
    raise ValueError("REMOTE_PORT is missing in your .env file.")
remote_port = int(remote_port_str)

required_vars = ["REMOTE_HOST", "REMOTE_DB", "REMOTE_USER", "REMOTE_PASS",
                 "GOOGLE_DRIVE_FOLDER_ID"]
for var in required_vars:
    if os.getenv(var) is None:
        raise ValueError(f"{var} is missing in your .env file.")

db_config = {
    'host': os.getenv("REMOTE_HOST"),
    'port': remote_port,
    'database': os.getenv("REMOTE_DB"),
    'user': os.getenv("REMOTE_USER"),
    'password': os.getenv("REMOTE_PASS"),
    'autocommit': False
}

# Google Drive API Config from .env
GOOGLE_DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID")
GD_SCOPES = ['https://www.googleapis.com/auth/drive.file']

# --- Local Paths & Dirs ---
SCRIPT_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
POSTING_BASE_DIR = Path("/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/Posting")
MUSIC_FOLDER = Path("/Volumes/Crucial4T/Music/Youtube Audio Library/Electronic") # Hardcoded music folder
CREDENTIALS_PATH = SCRIPT_DIR / "credentials.json" # For OAuth 2.0
TOKEN_PATH = SCRIPT_DIR / "token.json" # Stores user's access tokens

# SQL Query to fetch promos
query = """
WITH FilteredAndRecentPromos AS (
    SELECT
        id, title, category, price_discounted, price_original,
        discount_percent, rating_stars, reviews_count, BSR,
        created_at, image_url, affiliate_url, end_date
    FROM
        amazon_promos
    WHERE
        created_at >= (SELECT MAX(mca.created_at) FROM amazon_promos mca) - INTERVAL '1' HOUR
        AND created_at <= (SELECT MAX(mca.created_at) FROM amazon_promos mca)
        AND BSR > 0
        AND price_discounted > 8.00
        AND rating_stars > 3.0
        AND discount_percent > 39
),
RankedPromosInCategories AS (
    SELECT
        frp.*,
        ROW_NUMBER() OVER (PARTITION BY frp.category ORDER BY frp.BSR ASC, frp.reviews_count DESC) as rn
    FROM
        FilteredAndRecentPromos frp
)
SELECT
    id, title, category, price_discounted, price_original,
    discount_percent, rating_stars, reviews_count, BSR,
    created_at, image_url, affiliate_url, end_date
FROM
    RankedPromosInCategories
WHERE
    rn = 1
ORDER BY
    BSR ASC,
    reviews_count DESC
LIMIT 10;
"""

# --- FFmpeg Config (for MoviePy) ---
if os.path.exists("/opt/homebrew/bin/ffmpeg"):
    os.environ["IMAGEIO_FFMPEG_EXE"] = "/opt/homebrew/bin/ffmpeg"


# ------------------------
# ✅ PHASE 2: IMAGE GENERATION HELPERS
# ------------------------
def sanitize_filename(title: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in title)[:100]

def get_text_dimensions(draw: ImageDraw.ImageDraw, text: str,
                        font: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
                       ) -> tuple[float, float]:
    if not text:
        return 0.0, 0.0
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        width = float(bbox[2] - bbox[0])
        height = float(bbox[3] - bbox[1])
        return width, height
    except AttributeError:
        if hasattr(draw, 'textsize'):
            try:
                width, height = draw.textsize(text, font=font) # type: ignore[attr-defined]
                return float(width), float(height)
            except Exception:
                pass
        
        print("Warning: ImageDraw object could not get dimensions via textbbox or textsize. Estimating.")
        estimated_height = 15.0
        if isinstance(font, ImageFont.FreeTypeFont):
            try:
                ascent, descent = font.getmetrics()
                font_height = float(ascent + descent)
                if font_height > 0:
                    estimated_height = font_height
                elif hasattr(font, 'size') and isinstance(getattr(font, 'size'), (int, float)) and getattr(font, 'size') > 0:
                    estimated_height = float(getattr(font, 'size'))
            except AttributeError:
                pass
        
        estimated_char_width = int(estimated_height * 0.6)
        return float(len(text) * estimated_char_width), estimated_height

def _get_fallback_line_height(font_object: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont],
                              draw_object: Optional[ImageDraw.ImageDraw] = None) -> int:
    height: float = 0.0
    if isinstance(font_object, ImageFont.FreeTypeFont):
        try:
            ascent, descent = font_object.getmetrics()
            h_calc = float(ascent + descent)
            if h_calc > 0:
                height = h_calc
            elif hasattr(font_object, 'size'):
                size_attr = getattr(font_object, 'size', 0)
                if isinstance(size_attr, (int, float)) and size_attr > 0:
                    height = float(size_attr)
        except AttributeError:
             if hasattr(font_object, 'size'):
                size_attr = getattr(font_object, 'size', 0)
                if isinstance(size_attr, (int, float)) and size_attr > 0:
                    height = float(size_attr)
    elif draw_object:
        try:
            if hasattr(draw_object, 'textbbox'):
                bbox = draw_object.textbbox((0,0), "X", font=font_object)
                height = float(bbox[3] - bbox[1])
            elif hasattr(draw_object, 'textsize'):
                _w, h_ts = draw_object.textsize("X", font=font_object) # type: ignore[attr-defined]
                height = float(h_ts)
        except Exception:
            pass
    return int(math.ceil(height)) if height > 0 else 15

def wrap_text_and_draw(draw, text, y_start, max_width, max_lines, font, fill, line_spacing, canvas_width):
    lines = []
    if not text.strip():
        return y_start

    words = text.split()
    current_word_line = ""

    for word in words:
        test_line = f"{current_word_line} {word}".strip()
        line_w, _ = get_text_dimensions(draw, test_line, font)
        if line_w <= max_width:
            current_word_line = test_line
        else:
            if current_word_line:
                lines.append(current_word_line)
            current_word_line = word
    if current_word_line:
        lines.append(current_word_line)

    if not lines:
        return y_start

    current_y = float(y_start)
    lines_drawn_count = 0
    num_lines_to_render = min(len(lines), max_lines)

    if max_lines <= 0:
        return y_start

    for i in range(num_lines_to_render):
        line_text_to_render = lines[i]

        if (i == max_lines - 1) and (len(lines) > max_lines):
            ellipsis = "..."
            temp_text_for_line = lines[i]

            while len(temp_text_for_line) > 0:
                prospective_text = temp_text_for_line.rstrip() + ellipsis
                prospective_width, _ = get_text_dimensions(draw, prospective_text, font)
                if prospective_width <= max_width:
                    line_text_to_render = prospective_text
                    break
                temp_text_for_line = temp_text_for_line[:-1]
            else:
                ellipsis_width_only, _ = get_text_dimensions(draw, ellipsis, font)
                if ellipsis_width_only <= max_width:
                    line_text_to_render = ellipsis
                else:
                    fallback_text = lines[i]
                    while len(fallback_text) > 0:
                        fallback_width, _ = get_text_dimensions(draw, fallback_text, font)
                        if fallback_width <= max_width:
                            line_text_to_render = fallback_text
                            break
                        fallback_text = fallback_text[:-1]
                    if not fallback_text and len(lines[i]) > 0 :
                        first_char = lines[i][0]
                        if get_text_dimensions(draw, first_char, font)[0] <= max_width:
                           line_text_to_render = first_char
                        else:
                           line_text_to_render = ""
                    elif not fallback_text and not lines[i]:
                         line_text_to_render = ""


        final_line_width, final_line_height = get_text_dimensions(draw, line_text_to_render, font)
        x_position = (canvas_width - final_line_width) / 2.0

        if line_text_to_render:
            draw.text((x_position, current_y), line_text_to_render, font=font, fill=fill)

        if final_line_height == 0:
            representative_height = float(_get_fallback_line_height(font, draw))
            current_y += representative_height + line_spacing
        else:
            current_y += final_line_height + line_spacing
        lines_drawn_count += 1

    return current_y - line_spacing if lines_drawn_count > 0 else y_start

def round_to_nearest_half(number: float) -> float:
    return round(number * 2) / 2

def draw_star_polygon(draw, center_x, center_y, outer_radius, inner_radius, points=5, rotation_degrees=0, fill_color="orange", outline_color=None):
    angle_offset = -math.pi / 2 + math.radians(rotation_degrees)
    vertices = []
    for i in range(points * 2):
        angle = angle_offset + (i * math.pi / points)
        radius = outer_radius if i % 2 == 0 else inner_radius
        x = center_x + radius * math.cos(angle)
        y = center_y + radius * math.sin(angle)
        vertices.append((x, y))
    draw.polygon(vertices, fill=fill_color, outline=outline_color)


def generate_image_and_metadata(promo: Dict[str, Any], out_dir: Path):
    try:
        # --- Canvas and Image Setup ---
        canvas_width = 1080
        canvas_height = 1920
        canvas_bg_color = (255, 255, 255)
        canvas = Image.new("RGB", (canvas_width, canvas_height), color=canvas_bg_color)
        draw = ImageDraw.Draw(canvas)

        # --- Fonts ---
        font_path_bold = "/Library/Fonts/Arial Bold.ttf"
        font_path_regular = "/Library/Fonts/Arial.ttf"
        font_title: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
        font_reviews: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
        font_end_date: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
        font_website: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
        font_price_discounted: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]
        font_price_original: Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]

        try:
            font_discount = ImageFont.truetype(font_path_bold, 68)
            font_title = ImageFont.truetype(font_path_bold, 64)
            font_reviews = ImageFont.truetype(font_path_regular, 64)
            font_end_date = ImageFont.truetype(font_path_regular, 64)
            font_website = ImageFont.truetype(font_path_bold, 64)
            font_price_discounted = ImageFont.truetype(font_path_bold, 64)
            font_price_original = ImageFont.truetype(font_path_regular, 48)
        except IOError:
            print("Warning: Arial font not found. Using default font. Layout may differ.")
            try: font_discount = ImageFont.truetype(font_path_bold, 68);
            except IOError: font_discount = ImageFont.load_default() # type: ignore
            try: font_title = ImageFont.truetype(font_path_bold, 64);
            except IOError: font_title = ImageFont.load_default() # type: ignore
            try: font_reviews = ImageFont.truetype(font_path_regular, 64);
            except IOError: font_reviews = ImageFont.load_default() # type: ignore
            try: font_end_date = ImageFont.truetype(font_path_regular, 64);
            except IOError: font_end_date = ImageFont.load_default() # type: ignore
            try: font_website = ImageFont.truetype(font_path_bold, 64);
            except IOError: font_website = ImageFont.load_default() # type: ignore
            try: font_price_discounted = ImageFont.truetype(font_path_bold, 64);
            except IOError: font_price_discounted = ImageFont.load_default() # type: ignore
            try: font_price_original = ImageFont.truetype(font_path_regular, 48);
            except IOError: font_price_original = ImageFont.load_default() # type: ignore


        # --- Layout Padding & Sizes (using floats for precision) ---
        image_margin = 30.0
        padding_after_image = 50.0
        banner_height = 140.0
        banner_corner_radius = 25
        padding_after_banner = 35.0

        title_line_spacing = 24.0
        margin_title_top = 20.0
        title_max_width_ratio = 0.9
        padding_after_title = 55.0

        star_outer_radius = 32.0
        star_fill_color = "#F37021"
        star_inner_radius = star_outer_radius / 2.5
        star_spacing = 10.0
        padding_stars_reviews_text = 20.0
        padding_after_reviews_block = 55.0

        spacing_between_prices = 15.0
        strikethrough_line_width = 3
        padding_after_price = 55.0

        padding_after_end_date = 50.0

        # --- Product Image ---
        img_response = requests.get(promo['image_url'], timeout=30) # 30-second timeout
        img_response.raise_for_status() # Raise an exception for bad status codes
        product_img_original = Image.open(BytesIO(img_response.content)).convert("RGBA")
        img_content_width = float(canvas_width - (2 * image_margin))
        img_content_height = img_content_width
        product_img_resized = product_img_original.resize((int(img_content_width), int(img_content_height)))
        paste_x = image_margin
        paste_y = image_margin
        if product_img_resized.mode == 'RGBA':
            canvas.paste(product_img_resized, (int(paste_x), int(paste_y)), product_img_resized)
        else:
            canvas.paste(product_img_resized, (int(paste_x), int(paste_y)))
        current_y = paste_y + img_content_height

        # --- Discount Banner ---
        current_y += padding_after_image
        banner_y_start = current_y
        new_banner_width = float(canvas_width * 0.45)
        banner_x_start = (canvas_width - new_banner_width) / 2.0

        if hasattr(draw, 'rounded_rectangle'):
            draw.rounded_rectangle(
                xy=[banner_x_start, banner_y_start, banner_x_start + new_banner_width, banner_y_start + banner_height],
                radius=banner_corner_radius,
                fill="red"
            )
        else:
            print("Warning: Pillow version < 9.2.0. Drawing sharp-cornered banner.")
            draw.rectangle(
                [banner_x_start, banner_y_start, banner_x_start + new_banner_width, banner_y_start + banner_height],
                fill="red"
            )

        discount_text_str = f"{promo['discount_percent']}% OFF"
        text_w, text_h = get_text_dimensions(draw, discount_text_str, font_discount)
        text_x_position = banner_x_start + (new_banner_width - text_w) / 2.0
        text_y_position = banner_y_start + (banner_height - text_h) / 2.0
        draw.text(
            (text_x_position, text_y_position),
            discount_text_str,
            font=font_discount,
            fill="white"
        )
        current_y = banner_y_start + banner_height + padding_after_banner

        # --- Title (Centered, Max 2 lines) ---
        title_text_str = promo['title']
        title_max_draw_width = float(canvas_width * title_max_width_ratio)

        y_for_title_drawing = current_y + margin_title_top

        y_after_title_text = wrap_text_and_draw(draw, title_text_str, y_for_title_drawing, title_max_draw_width, 2, font_title, "black", title_line_spacing, canvas_width)

        if title_text_str and title_text_str.strip():
            current_y = y_after_title_text
        else:
            current_y = y_for_title_drawing
            empty_line_height = float(_get_fallback_line_height(font_title, draw))
            current_y += empty_line_height

        current_y += padding_after_title


        # --- Stars and Reviews Count (Centered) ---
        rating_value = float(promo['rating_stars'])
        rounded_rating = round_to_nearest_half(rating_value)
        num_full_stars_to_render = int(rounded_rating)
        has_half_star_to_render = (rounded_rating - num_full_stars_to_render) == 0.5

        total_star_placeholders = math.ceil(rounded_rating)
        if total_star_placeholders == 0 and rating_value > 0:
            total_star_placeholders = 1
            has_half_star_to_render = True
            num_full_stars_to_render = 0


        reviews_text_str = f"({promo['reviews_count']} reviews)"
        reviews_text_w, reviews_text_h = get_text_dimensions(draw, reviews_text_str, font_reviews)
        star_effective_diameter = star_outer_radius * 2.0
        stars_block_width = (total_star_placeholders * star_effective_diameter) + \
                            (max(0, total_star_placeholders - 1) * star_spacing)
        combined_width_stars_reviews = stars_block_width + padding_stars_reviews_text + reviews_text_w
        if total_star_placeholders == 0:
             combined_width_stars_reviews = reviews_text_w
             stars_block_width = 0.0

        start_x_combined_block = (canvas_width - combined_width_stars_reviews) / 2.0
        current_star_pos_x = start_x_combined_block

        star_block_render_height = star_effective_diameter if total_star_placeholders > 0 else 0.0
        overall_element_height = max(star_block_render_height, reviews_text_h)
        star_center_y = current_y + overall_element_height / 2.0
        reviews_text_draw_y = current_y + (overall_element_height - reviews_text_h) / 2.0


        for i in range(total_star_placeholders):
            star_center_x = current_star_pos_x + star_outer_radius
            is_this_star_a_half = (i == num_full_stars_to_render and has_half_star_to_render)

            if i < num_full_stars_to_render or is_this_star_a_half:
                draw_star_polygon(draw, star_center_x, star_center_y,
                                  star_outer_radius, star_inner_radius,
                                  fill_color=star_fill_color)

            if is_this_star_a_half:
                rect_x0 = star_center_x
                rect_y0 = star_center_y - star_outer_radius
                rect_x1 = star_center_x + star_outer_radius
                rect_y1 = star_center_y + star_outer_radius
                draw.rectangle([rect_x0, rect_y0, rect_x1, rect_y1], fill=canvas_bg_color)

            current_star_pos_x += star_effective_diameter + star_spacing

        if total_star_placeholders > 0:
            reviews_text_x_pos = start_x_combined_block + stars_block_width + padding_stars_reviews_text
        else:
            reviews_text_x_pos = (canvas_width - reviews_text_w) / 2.0
        draw.text((reviews_text_x_pos, reviews_text_draw_y), reviews_text_str, font=font_reviews, fill=star_fill_color)
        current_y += overall_element_height + padding_after_reviews_block


        # --- Price Line (Discounted and Original with Strikethrough) ---
        price_line_start_y = current_y

        discounted_price_str = f"${float(promo['price_discounted']):.2f}*"
        original_price_str = f"${float(promo['price_original']):.2f}"

        dp_w, dp_h = get_text_dimensions(draw, discounted_price_str, font_price_discounted)
        op_w, op_h = get_text_dimensions(draw, original_price_str, font_price_original)

        total_price_block_width = dp_w + spacing_between_prices + op_w
        price_block_start_x = (canvas_width - total_price_block_width) / 2.0

        max_price_text_h = max(dp_h, op_h)
        y_pos_dp = price_line_start_y + (max_price_text_h - dp_h) / 2.0
        y_pos_op = price_line_start_y + (max_price_text_h - op_h) / 2.0

        current_x_for_prices = price_block_start_x
        draw.text((current_x_for_prices, y_pos_dp), discounted_price_str, font=font_price_discounted, fill="black")
        current_x_for_prices += dp_w + spacing_between_prices

        original_price_text_x = current_x_for_prices
        draw.text((original_price_text_x, y_pos_op), original_price_str, font=font_price_original, fill="black")

        strikethrough_y_offset_factor = 0.55
        strikethrough_y = y_pos_op + (op_h * strikethrough_y_offset_factor) - (strikethrough_line_width / 2.0)
        draw.line(
            [(original_price_text_x, strikethrough_y), (original_price_text_x + op_w, strikethrough_y)],
            fill="black",
            width=strikethrough_line_width
        )
        current_y = price_line_start_y + max_price_text_h
        current_y += padding_after_price


        # --- End Date (Red, Centered) ---
        end_date_text_str = "Ends soon"
        if promo.get('end_date'):
            try:
                end_date_val = promo['end_date']
                end_date_dt_obj = None
                if isinstance(end_date_val, str):
                    end_date_val = end_date_val.replace("Z", "+00:00")
                    end_date_dt_obj = datetime.fromisoformat(end_date_val)
                elif isinstance(end_date_val, datetime):
                    end_date_dt_obj = end_date_val
                else:
                    raise TypeError(f"Unsupported date format: {type(end_date_val)}")

                if end_date_dt_obj:
                    end_date_text_str = end_date_dt_obj.strftime("Ends: %m/%d/%Y, 11:59 PM")
            except (TypeError, ValueError) as e:
                print(f"Error parsing end_date '{promo['end_date']}': {e}")

        end_date_w, end_date_h = get_text_dimensions(draw, end_date_text_str, font_end_date)
        draw.text(((canvas_width - end_date_w) / 2.0, current_y), end_date_text_str, font=font_end_date, fill="red")
        current_y += end_date_h + padding_after_end_date

        # --- Website URL (Centered, Larger Font, Black) ---
        website_text_str = "deals.hsusguide.com"
        website_w, website_h = get_text_dimensions(draw, website_text_str, font_website)
        website_y_final = max(current_y, canvas_height - website_h - 40.0)
        draw.text(((canvas_width - website_w) / 2.0, website_y_final), website_text_str, font=font_website, fill="black")

        # --- Saving and Metadata ---
        file_generation_timestamp = datetime.now().strftime("%Y%m%d%H%M%S") # This is for unique image filename
        sanitized_title_val = sanitize_filename(promo['title'])
        filename = f"{sanitized_title_val}_{file_generation_timestamp}"
        image_path = out_dir / f"{filename}.png"
        json_path = out_dir / f"{filename}.json"
        canvas.save(image_path)

        caption = (
            f"\U0001F525 {promo['discount_percent']}% OFF on {promo['title']}! Now only ${float(promo['price_discounted']):.2f} (was ${float(promo['price_original']):.2f}) — "
            f"deal {end_date_text_str.lower() if end_date_text_str != 'Ends soon' else 'ends soon'}! ⭐ Rated {promo['rating_stars']} by {promo['reviews_count']} shoppers."
        )
        metadata = {
            "caption": caption,
            "affiliate_url": promo['affiliate_url'],
            "tags": ["AmazonDeals", "PromoCode", "ShopSmart", "deals.hsusguide.com"]
        }
        with open(json_path, "w") as f:
            json.dump(metadata, f, indent=2)

        return image_path, json_path, "success", ""

    except requests.exceptions.RequestException as e:
        print(f"Error fetching image {promo.get('image_url', 'N/A')}: {e}")
        return None, None, "failed", f"Network error fetching image: {e}"
    except IOError as e:
        print(f"Error processing image or font {promo.get('image_url', 'N/A')}: {e}")
        return None, None, "failed", f"Image/font processing error: {e}"
    except Exception as e:
        print(f"An unexpected error in generate_image_and_metadata for '{promo.get('title', 'N/A')}': {e}")
        import traceback
        traceback.print_exc()
        return None, None, "failed", str(e)


# ------------------------
# ✅ PHASE 3: VIDEO SLIDESHOW HELPERS
# ------------------------
def get_duration(path: Path) -> float:
    """
    Return the duration (in seconds) of a media file using moviepy.
    Supports common video (mp4, mov, avi, mkv, flv) and audio (mp3, wav, aac, m4a, flac) extensions.
    """
    if not path.is_file():
        print(f"Error: Media file not found: {path}")
        return 0.0

    suffix = path.suffix.lower()
    if suffix in {".mp4", ".mov", ".avi", ".mkv", ".flv"}:
        try:
            from moviepy.editor import VideoFileClip
            clip = VideoFileClip(str(path))
        except Exception:
            clip = ImageClip(str(path)) # Fallback for metadata reading
        dur = clip.duration
        clip.close()
        return dur

    elif suffix in {".mp3", ".wav", ".aac", ".m4a", ".flac"}:
        clip = AudioFileClip(str(path))
        dur = clip.duration
        clip.close()
        return dur

    else:
        raise ValueError(f"Unsupported extension for duration lookup: {suffix}")


def build_ffmpeg_merge_command(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    loop_audio: bool
) -> list[str]:
    """
    Build the FFmpeg command for merging video and audio.
    """
    cmd: list[str] = ["ffmpeg", "-y"]

    if loop_audio:
        cmd += ["-stream_loop", "-1", "-i", str(audio_path)]
    else:
        cmd += ["-i", str(audio_path)]

    cmd += [
        "-i", str(video_path), # Video as second input
        "-map", "1:v",        # take video stream from second input
        "-map", "0:a",        # take audio stream from first input
        "-c:v", "copy",       # copy video track (no re-encode by FFmpeg in this step)
        "-c:a", "aac",        # re-encode audio track to AAC for broader compatibility
        "-b:a", "192k",       # specify audio bitrate (e.g., 192kbps)
        "-shortest",          # cut when the shortest stream ends (i.e. when video ends)
        str(output_path)
    ]
    return cmd


def create_slideshow_silence_only(
    image_folder: Path,
    intermediate_video: Path,
    image_duration: float = 2.0
) -> float:
    """
    Build a “silent” slideshow video from all images in `image_folder`.
    Each image is shown for `image_duration` seconds, at its native resolution.
    The resulting file is saved to `intermediate_video`. Returns total duration.
    """
    if not image_folder.is_dir():
        print(f"Error: Image folder not found for slideshow: {image_folder}")
        return 0.0 # Return 0.0 to indicate failure without sys.exit()

    supported_exts = {".jpg", ".jpeg", ".png", ".bmp", ".tiff"} # PNG is what amazon_promo_poster creates
    image_files = sorted([
        f for f in os.listdir(image_folder)
        if Path(f).suffix.lower() in supported_exts
    ])

    if not image_files:
        print(f"Error: No image files found in {image_folder} for slideshow creation.")
        return 0.0 # Return 0.0 to indicate failure without sys.exit()

    clips = []
    for fname in image_files:
        path = image_folder / fname
        try:
            clip = ImageClip(str(path)).set_duration(image_duration)
            clips.append(clip)
        except Exception as e:
            print(f"Warning: Could not create clip from image {path}: {e}. Skipping this image.")
            continue # Skip problematic image

    if not clips:
        print("Error: No valid image clips could be created for slideshow.")
        return 0.0

    slideshow = concatenate_videoclips(clips, method="compose")
    total_duration = slideshow.duration

    slideshow.write_videofile(
        str(intermediate_video),
        fps=30, # Set to 30 FPS as per discussion
        codec="libx264",
        audio=False,
        verbose=False,
        logger=None
    )

    slideshow.close()
    for clip in clips:
        clip.close()

    return total_duration


def pick_random_mp3(music_folder: Path) -> Optional[Path]:
    """
    Returns a random .mp3 file from the given folder. Returns None if none found or folder doesn't exist.
    """
    if not music_folder.is_dir():
        print(f"Error: Music folder not found: {music_folder}. Cannot pick MP3.")
        return None

    mp3_candidates = [
        f for f in os.listdir(music_folder)
        if Path(f).suffix.lower() == ".mp3"
    ]
    if not mp3_candidates:
        print(f"Error: No .mp3 files found in {music_folder}.")
        return None

    chosen = random.choice(mp3_candidates)
    return music_folder / chosen

# ------------------------
# ✅ PHASE 4: Google Drive Upload Function
# ------------------------
def upload_file_to_google_drive(file_path: Path, folder_id: str) -> Optional[str]:
    """
    Uploads a file to a specific Google Drive folder using user credentials.
    """
    creds = None
    # The file token.json stores the user's access and refresh tokens, and is
    # created automatically when the authorization flow completes for the first time.
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), GD_SCOPES)

    # If there are no (valid) credentials available, let the user log in.
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"Could not refresh token: {e}. Re-running authorization.")
                creds = None # Force re-authentication
        if not creds:
            if not CREDENTIALS_PATH.is_file():
                print(f"Error: OAuth 2.0 credentials file not found at {CREDENTIALS_PATH}")
                print("Please download it from Google Cloud Console and place it there.")
                return None
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), GD_SCOPES)
            creds = flow.run_local_server(port=0)
        # Save the credentials for the next run
        with open(TOKEN_PATH, 'w') as token:
            token.write(creds.to_json())

    if not file_path.is_file():
        print(f"Error: File to upload to GDrive not found at {file_path}")
        return None

    try:
        service = build('drive', 'v3', credentials=creds)

        file_metadata = {
            'name': file_path.name,
            'parents': [folder_id]
        }

        media = MediaFileUpload(str(file_path), mimetype='video/mp4', resumable=True)

        print(f"Uploading '{file_path.name}' to Google Drive folder '{folder_id}'...")
        request = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id, webViewLink'
        )
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"Uploaded {int(status.progress() * 100)}%")
        
        if response.get('id'):
            print(f"Successfully uploaded file. File ID: {response.get('id')}")
            print(f"View Link: {response.get('webViewLink')}")
            return response.get('webViewLink')
        else:
            print("Error: No file ID received in GDrive upload response.")
            return None

    except HttpError as error:
        print(f"An HTTP error occurred during GDrive upload: {error}")
        return None
    except Exception as e:
        print(f"An unexpected error occurred during Google Drive upload: {e}")
        return None

# ------------------------
# ✅ PHASE 5: MAIN EXECUTION LOGIC & LOGGING
# ------------------------
def main():
    conn = None
    cursor = None
    log_cursor = None
    promos: List[Dict[str, Any]] = []

    print("Starting Amazon Hourly Video Creation and Google Drive Upload script...")

    # --- DB Connection & Promo Fetch ---
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        print("Executing SQL query to fetch promos...")
        cursor.execute(query)
        promos = cast(List[Dict[str, Any]], cursor.fetchall())
        cursor.close()
        cursor = None # Close and set to None immediately

        if not conn.is_connected():
            print("Error: Database connection lost before creating log_cursor. Attempting to reconnect...")
            conn.ping(reconnect=True, attempts=3, delay=1)
            if not conn.is_connected():
                 raise RuntimeError("Failed to re-establish database connection after ping/reconnect.")
            print("Successfully reconnected.")

        log_cursor = conn.cursor()

        if not promos:
            print("No new promos found matching criteria. Exiting.")
            return

        print(f"Found {len(promos)} promos matching criteria.")

        # --- File Organization (for Images and Video) ---
        current_processing_time = datetime.now()
        date_folder_str = current_processing_time.strftime("%Y-%m-%d")
        time_folder_str = current_processing_time.strftime("%H-%M")
        
        out_dir_for_current_batch = POSTING_BASE_DIR / date_folder_str / time_folder_str

        try:
            out_dir_for_current_batch.mkdir(parents=True, exist_ok=True)
            print(f"Output directory for batch: {out_dir_for_current_batch}")
        except OSError as e:
            print(f"Error creating output directory {out_dir_for_current_batch}: {e}. Exiting.")
            raise # Re-raise if directory creation is critical

        # --- Logging Table Setup ---
        try:
            log_cursor.execute("""
            CREATE TABLE IF NOT EXISTS amazon_post_log (
                id INT AUTO_INCREMENT PRIMARY KEY,
                promo_id INT,
                promo_title TEXT,
                post_date DATETIME,
                image_path TEXT,
                json_path TEXT,
                video_path TEXT,
                status VARCHAR(20), -- Single status column
                posted_to JSON,
                error_message TEXT
            );
            """)
            conn.commit()
            print("Ensured 'amazon_post_log' table exists and schema is up-to-date.")
        except mysql.connector.Error as err:
            print(f"Failed creating/ensuring table 'amazon_post_log': {err}. Database logging may be affected.")
            log_cursor = None # Disable further logging if table creation failed

        # --- Generate Post Images + Metadata ---
        processed_image_count = 0
        current_batch_image_files = [] # To store image paths for slideshow
        
        print("\n--- Generating Images and Metadata for each promo ---")
        for i, promo_item in enumerate(promos):
            print(f"Processing promo {i+1}/{len(promos)}: '{promo_item.get('title', 'N/A')}'")
            img_path, js_path, status, err_msg = generate_image_and_metadata(promo_item, out_dir_for_current_batch)

            promo_id_val = promo_item.get('id')
            db_promo_id = None
            if isinstance(promo_id_val, int): db_promo_id = promo_id_val
            elif isinstance(promo_id_val, str):
                try: db_promo_id = int(promo_id_val)
                except ValueError: print(f"Warning: Could not convert promo id '{promo_id_val}' to int for logging.")

            log_entry_status = status
            log_entry_error = err_msg

            if status == "success":
                processed_image_count += 1
                current_batch_image_files.append(img_path)
                print(f"  ✔ Image and JSON created: {img_path}")
            else:
                print(f"  ✘ Failed to create image/JSON for promo: {log_entry_error}")

            # Log individual image/JSON creation status
            if log_cursor and conn.is_connected():
                try:
                    sql_data = (
                        db_promo_id,
                        promo_item.get('title'),
                        str(img_path) if img_path else None,
                        str(js_path) if js_path else None,
                        log_entry_status,
                        json.dumps({"instagram": False, "TikTok": False, "facebook": False, "pinterest": False}),
                        log_entry_error if log_entry_error else None
                    )
                    print(f"DEBUG: Attempting to log image status with data: {sql_data}")
                    log_cursor.execute("""
                        INSERT INTO amazon_post_log (promo_id, promo_title, post_date, image_path, json_path, status, posted_to, error_message, video_path)
                        VALUES (%s, %s, NOW(), %s, %s, %s, %s, %s, NULL);
                    """, sql_data)
                    conn.commit()
                    print("DEBUG: Successfully logged image status.")
                except mysql.connector.Error as db_err:
                    print(f"Database error logging image/JSON for promo '{promo_item.get('title', 'N/A')}': {db_err}")
                    if conn.is_connected():
                        try: conn.rollback()
                        except mysql.connector.Error as rb_err: print(f"Error during rollback: {rb_err}")
            else:
                print("Skipping database logging for image/JSON due to connection/cursor issue.")
        
        print(f"\n--- Finished image generation. Created {processed_image_count} images. ---")

        # --- Video Slideshow Creation ---
        final_video_path: Optional[Path] = None
        video_creation_status = "not_attempted"
        video_error_message: Optional[str] = None
        
        if processed_image_count > 0:
            print("\n--- Starting video slideshow creation ---")
            video_timestamp = current_processing_time.strftime("%Y%m%d%H%M")
            video_filename = f"amazon_promo_codes_from_{video_timestamp}.mp4"
            final_video_path = out_dir_for_current_batch / video_filename
            tmp_slideshow_video_path = out_dir_for_current_batch / "video_only_temp.mp4"

            try:
                print(f">> Generating silent slideshow from images in: {out_dir_for_current_batch}")
                total_duration = create_slideshow_silence_only(
                    image_folder=out_dir_for_current_batch,
                    intermediate_video=tmp_slideshow_video_path,
                    image_duration=2.0
                )
                if total_duration == 0.0:
                    raise RuntimeError("Slideshow creation failed or no valid clips generated.")
                print(f"   ✔ Silent slideshow created: {tmp_slideshow_video_path} (duration: {total_duration:.2f} sec)")

                chosen_mp3 = pick_random_mp3(MUSIC_FOLDER)
                if not chosen_mp3:
                    raise RuntimeError(f"No MP3 found in music folder: {MUSIC_FOLDER}")
                print(f">> Chosen random MP3: {chosen_mp3}")

                audio_duration = get_duration(chosen_mp3)
                loop_audio = audio_duration < total_duration
                print(f"   • Audio is {'shorter' if loop_audio else 'longer/equal'} ({audio_duration:.2f}s) than slideshow ({total_duration:.2f}s). Audio will be {'looped' if loop_audio else 'trimmed'}.")

                ffmpeg_cmd = build_ffmpeg_merge_command(
                    video_path=tmp_slideshow_video_path,
                    audio_path=chosen_mp3,
                    output_path=final_video_path,
                    loop_audio=loop_audio
                )

                print(">> Running FFmpeg to mux audio into slideshow...")
                result = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, check=False)

                if result.returncode == 0:
                    print(f"   ✔ Final video saved locally as: {final_video_path}")
                    video_creation_status = "success"
                else:
                    video_creation_status = "failed_ffmpeg"
                    video_error_message = f"FFmpeg failed: {result.stderr}"
                    print(f"   ✘ FFmpeg failed: {result.stderr}")
            
            except FileNotFoundError:
                video_creation_status = "failed_ffmpeg_not_found"
                video_error_message = "FFmpeg not found. Ensure FFmpeg is installed and on PATH."
                print(f"   ✘ Error: {video_error_message}")
            except Exception as e:
                video_creation_status = "failed_video_creation"
                video_error_message = f"Video creation failed: {e}"
                print(f"   ✘ Video creation failed: {e}")
            finally:
                if tmp_slideshow_video_path.exists():
                    try:
                        tmp_slideshow_video_path.unlink()
                        print(f">> Deleted intermediate slideshow file: {tmp_slideshow_video_path}")
                    except Exception as e_del:
                        print(f"Warning: Could not delete intermediate file {tmp_slideshow_video_path}: {e_del}")
        else:
            print("Skipping video creation: No images were successfully generated for this batch.")

        # --- LOG LOCAL VIDEO and UPLOAD TO GDRIVE (Reordered Logic) ---
        video_log_id = None
        google_drive_link: Optional[str] = None
        google_drive_upload_status = "not_attempted"

        # Step 1: Log local video creation first (if it was successful)
        if video_creation_status == "success" and final_video_path:
            if log_cursor and conn:
                try:
                    conn.ping(reconnect=True, attempts=3, delay=1)
                    sql_data = (
                        f"Batch Video ({date_folder_str}/{time_folder_str})",
                        str(final_video_path), # Log local path first
                        video_creation_status,
                        json.dumps({"instagram": False, "TikTok": False, "facebook": False, "pinterest": False}),
                        video_error_message if video_error_message else None
                    )
                    print(f"DEBUG: Attempting to log local video creation with data: {sql_data}")
                    log_cursor.execute("""
                        INSERT INTO amazon_post_log (promo_id, promo_title, post_date, image_path, json_path, video_path, status, posted_to, error_message)
                        VALUES (NULL, %s, NOW(), NULL, NULL, %s, %s, %s, %s);
                    """, sql_data)
                    conn.commit()
                    video_log_id = log_cursor.lastrowid # Capture the ID of this new log entry
                    print(f"DEBUG: Successfully logged local video creation. ID: {video_log_id}")
                except mysql.connector.Error as db_err:
                    print(f"Database error logging local video status: {db_err}")
                    if conn.is_connected():
                        try: conn.rollback()
                        except mysql.connector.Error as rb_err: print(f"Error during rollback: {rb_err}")
            
            # Step 2: Now, upload to Google Drive as the last major step
            # ✅ FIX: Added a check to ensure GOOGLE_DRIVE_FOLDER_ID is not None
            if GOOGLE_DRIVE_FOLDER_ID:
                print("\n--- Starting Google Drive upload ---")
                try:
                    google_drive_link = upload_file_to_google_drive(final_video_path, GOOGLE_DRIVE_FOLDER_ID)
                    if google_drive_link:
                        google_drive_upload_status = "uploaded"
                        print(f"   ✔ Video uploaded to Google Drive. Link: {google_drive_link}")
                        # Step 3: Update the database record with the GDrive link
                        if video_log_id and log_cursor and conn:
                            try:
                                conn.ping(reconnect=True, attempts=1, delay=0) # Quick check, no long wait
                                sql_data = (google_drive_link, google_drive_upload_status, video_log_id)
                                print(f"DEBUG: Attempting to update video log with GDrive link. Data: {sql_data}")
                                log_cursor.execute("""
                                    UPDATE amazon_post_log SET video_path = %s, status = %s WHERE id = %s;
                                """, sql_data)
                                conn.commit()
                                print(f"DEBUG: Successfully updated video log {video_log_id} with GDrive link.")
                            except mysql.connector.Error as db_err:
                                print(f"Database error updating record {video_log_id} with GDrive link: {db_err}")
                        # Finally, delete the local file
                        try:
                            final_video_path.unlink()
                            print(f">> Deleted local video file: {final_video_path}")
                        except Exception as e_del:
                            print(f"Warning: Could not delete local video file {final_video_path}: {e_del}")
                    else:
                        google_drive_upload_status = "failed_upload"
                        print("   ✘ Google Drive upload failed.")
                except Exception as e:
                    google_drive_upload_status = "failed_exception"
                    print(f"   ✘ An error occurred during Google Drive upload: {e}")
            else:
                print("Skipping Google Drive upload: GOOGLE_DRIVE_FOLDER_ID is not set in the environment.")


    except mysql.connector.Error as err:
        print(f"A MySQL connection or operational error occurred: {err}")
    except RuntimeError as err:
        print(str(err))
    except Exception as e:
        print(f"An unexpected error occurred at the main script level: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Cleanup DB resources
        if cursor:
            try: cursor.close()
            except mysql.connector.Error: pass
        if log_cursor:
            try: log_cursor.close()
            except mysql.connector.Error: pass
        if conn and conn.is_connected():
            try:
                conn.close()
                print("Database connection closed.")
            except mysql.connector.Error as e:
                print(f"Error closing database connection: {e}")
        else:
            print("No active database connection to close or connection already closed.")

    print("✅ All done!")

if __name__ == "__main__":
    main()
