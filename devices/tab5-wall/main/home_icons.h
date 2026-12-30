/* Made by tools/make_home_icons.py: do not edit; run it again instead. */
#pragma once
#include "lvgl.h"

typedef enum {HI_BULB, HI_POWER, HI_AIR, HI_THERMO, HI_WINDOW, HI_LOCK, HI_SPEAKER, HI_SPARK, HI_VACUUM, HI_PERSON, HI_DROP, HI_LIST, HI_SPEED, HI_CLOUD, HI_DOOR, HI_BOLT, HI_SUN, HI_SENSOR, HI_TUNE, HI_COUNT} home_icon_t;
typedef enum {HI_SMALL, HI_BIG} home_icon_size_t;

/** An icon of the Home view at one of its two sizes (P(30), P(44): made for this board's screen). */
const lv_image_dsc_t *home_icon(home_icon_t which, home_icon_size_t size);
