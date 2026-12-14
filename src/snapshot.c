/* Public snapshot allocation and accessors. Every accessor copies out of the snapshot. */
#include <stdlib.h>
#include <string.h>

#include "context.h"
#include "inventory.h"

/** Copies a fixed-size record after checking the caller's structure size. */
static int32_t copy_record(const void *source, size_t record_size, void *output,
                           uint32_t output_size)
{
    if (output_size < record_size)
    {
        return RS3_E_ABI;
    }
    memcpy(output, source, record_size);
    return RS3_OK;
}

/** Copies an array prefix after reporting the required count. */
static int32_t copy_records(const void *source, uint32_t record_count, size_t record_size,
                            void *output, uint32_t capacity, uint32_t *required)
{
    *required = record_count;
    if (capacity < record_count)
    {
        return RS3_E_BUFFER;
    }
    if (record_count != 0 && output == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    if (record_count != 0)
    {
        memcpy(output, source, record_count * record_size);
    }
    return RS3_OK;
}

int32_t rs3_snapshot_create(rs3_snapshot **out)
{
    if (out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    *out = calloc(1, sizeof **out);
    return *out != NULL ? RS3_OK : RS3_E_MEMORY;
}

void rs3_snapshot_destroy(rs3_snapshot *snapshot)
{
    free(snapshot);
}

int32_t rs3_snapshot_info(const rs3_snapshot *snapshot, rs3_info *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_pointer_object(const rs3_snapshot *snapshot, rs3_position *tile,
                                    uint32_t tile_size)
{
    if (!snapshot || !tile || tile_size < sizeof *tile)
    {
        return -1;
    }
    *tile = snapshot->pointer_object_tile;
    return tile->valid && snapshot->pointer_walk.valid ? snapshot->pointer_object_id : -1;
}

int32_t rs3_snapshot_pointer_component(const rs3_snapshot *snapshot, int32_t *child)
{
    if (!snapshot || !child || !snapshot->pointer_walk.valid || snapshot->pointer_component <= 0)
    {
        return -1;
    }
    *child = snapshot->pointer_child;
    return snapshot->pointer_component;
}

int32_t rs3_snapshot_revolution_menu(const rs3_snapshot *snapshot)
{
    if (!snapshot ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->revolution_menu;
}

int32_t rs3_snapshot_pointer_walk(const rs3_snapshot *snapshot, rs3_pointer_walk *out,
                                  uint32_t out_size)
{
    if (!snapshot || !out)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->pointer_walk, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_auto_retaliate(const rs3_snapshot *snapshot, int32_t *out)
{
    if (!snapshot || !out)
    {
        return RS3_E_ARGUMENT;
    }
    *out = snapshot->info.status == RS3_AVAILABLE || snapshot->info.status == RS3_PARTIAL
               ? snapshot->auto_retaliate
               : -1;
    return RS3_OK;
}

int32_t rs3_snapshot_telos_cleanse(const rs3_snapshot *snapshot, rs3_telos_cleanse *out,
                                  uint32_t out_size)
{
    if (!snapshot || !out)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->telos_cleanse, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_hazard_info(const rs3_snapshot *snapshot, rs3_hazard_info *out,
                                uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->hazard_info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_hazards(const rs3_snapshot *snapshot, rs3_hazard *out, uint32_t capacity,
                            uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->hazards, snapshot->hazard_info.count, sizeof *out, out,
                        capacity, required);
}

const char *rs3_snapshot_client_version(const rs3_snapshot *snapshot)
{
    return snapshot != NULL && snapshot->profile != NULL ? snapshot->profile->version : "";
}

int32_t rs3_snapshot_player(const rs3_snapshot *snapshot, rs3_player *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->player, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_lodestone_unlocks(const rs3_snapshot *snapshot)
{
    if (snapshot == NULL ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->lodestone_unlocks;
}

uint32_t rs3_snapshot_lodestone_known(const rs3_snapshot *snapshot)
{
    return rs3_snapshot_lodestone_unlocks(snapshot) < 0 ? 0 : snapshot->lodestone_known;
}

int32_t rs3_snapshot_revolution(const rs3_snapshot *snapshot)
{
    if (!snapshot ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->revolution;
}

int32_t rs3_snapshot_lodestone_open(const rs3_snapshot *snapshot)
{
    if (snapshot == NULL ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->lodestone_open;
}

int32_t rs3_snapshot_fishing_full_message(const rs3_snapshot *snapshot)
{
    if (snapshot == NULL ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->fishing_full_message;
}

int32_t rs3_snapshot_tutorial_dialog(const rs3_snapshot *snapshot)
{
    if (snapshot == NULL ||
        (snapshot->info.status != RS3_AVAILABLE && snapshot->info.status != RS3_PARTIAL))
    {
        return -1;
    }
    return snapshot->tutorial_dialog;
}

int32_t rs3_snapshot_divination_base_level(const rs3_snapshot *snapshot)
{
    return snapshot != NULL ? snapshot->divination_base_level : 0;
}

int32_t rs3_snapshot_fishing_base_level(const rs3_snapshot *snapshot)
{
    return snapshot != NULL ? snapshot->fishing_base_level : 0;
}

int32_t rs3_snapshot_position(const rs3_snapshot *snapshot, rs3_position *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->position, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_spatial(const rs3_snapshot *snapshot, rs3_spatial_info *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->spatial, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_npc_spatial(const rs3_snapshot *snapshot, rs3_actor_spatial *out,
                                 uint32_t capacity, uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->npc_spatial, snapshot->spatial.npc_count, sizeof *out,
                        out, capacity, required);
}

int32_t rs3_snapshot_combat(const rs3_snapshot *snapshot, rs3_combat_state *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->combat, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_player_hit_info(const rs3_snapshot *snapshot, rs3_player_hit_info *out,
                                     uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->player_hit_info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_player_hits(const rs3_snapshot *snapshot, rs3_hit *out, uint32_t capacity,
                                 uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->player_hits, snapshot->player_hit_info.hit_count, sizeof *out,
                        out, capacity, required);
}

int32_t rs3_snapshot_inventory_info(const rs3_snapshot *snapshot, rs3_inventory_info *out,
                                    uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->inventory_info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_npcs(const rs3_snapshot *snapshot, rs3_npc *out, uint32_t capacity,
                          uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->npcs, snapshot->info.npc_count, sizeof *out, out, capacity,
                        required);
}

int32_t rs3_snapshot_npc_animations(const rs3_snapshot *snapshot, rs3_npc_animation *out,
                                    uint32_t capacity, uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->npc_animations, snapshot->info.npc_count, sizeof *out, out,
                        capacity, required);
}

int32_t rs3_snapshot_hits(const rs3_snapshot *snapshot, rs3_hit *out, uint32_t capacity,
                          uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->hits, snapshot->info.hit_count, sizeof *out, out, capacity,
                        required);
}

int32_t rs3_snapshot_abilities(const rs3_snapshot *snapshot, rs3_ability *out, uint32_t capacity,
                               uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->abilities, snapshot->inventory_info.ability_count, sizeof *out,
                        out, capacity, required);
}

static int item_in_container(const rs3_item *item, uint32_t container_id)
{
    return container_id == RS3_CONTAINER_ALL || item->container_id == container_id;
}

int32_t rs3_snapshot_items(const rs3_snapshot *snapshot, uint32_t container_id, rs3_item *out,
                           uint32_t capacity, uint32_t *required)
{
    if (snapshot == NULL || required == NULL ||
        (container_id != RS3_CONTAINER_ALL && container_id != RS3_CONTAINER_BACKPACK &&
         container_id != RS3_CONTAINER_EQUIPMENT))
    {
        return RS3_E_ARGUMENT;
    }
    uint32_t item_count =
        snapshot->inventory_info.backpack_count + snapshot->inventory_info.equipment_count;
    *required = 0;
    for (uint32_t index = 0; index < item_count; index++)
    {
        if (item_in_container(&snapshot->items[index], container_id))
        {
            (*required)++;
        }
    }
    if (capacity < *required)
    {
        return RS3_E_BUFFER;
    }
    if (*required != 0 && out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    uint32_t written = 0;
    for (uint32_t index = 0; index < item_count; index++)
    {
        if (item_in_container(&snapshot->items[index], container_id))
        {
            out[written++] = snapshot->items[index];
        }
    }
    return RS3_OK;
}

int32_t rs3_snapshot_interface_info(const rs3_snapshot *snapshot, rs3_interface_info *out,
                                    uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->interface_info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_interfaces(const rs3_snapshot *snapshot, rs3_interface_observation *out,
                                uint32_t capacity, uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->interfaces, snapshot->interface_info.interface_count,
                        sizeof *out, out, capacity, required);
}

int32_t rs3_snapshot_action_bar(const rs3_snapshot *snapshot, rs3_action_bar_slot *out,
                                uint32_t capacity, uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->action_bar, snapshot->interface_info.action_bar_count,
                        sizeof *out, out, capacity, required);
}

int32_t rs3_snapshot_encounter(const rs3_snapshot *snapshot, rs3_encounter_state *out, uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->encounter, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_effects_info(const rs3_snapshot *snapshot, rs3_effects_info *out,
                                  uint32_t out_size)
{
    if (snapshot == NULL || out == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_record(&snapshot->effects_info, sizeof *out, out, out_size);
}

int32_t rs3_snapshot_effects(const rs3_snapshot *snapshot, rs3_effect *out, uint32_t capacity,
                             uint32_t *required)
{
    if (snapshot == NULL || required == NULL)
    {
        return RS3_E_ARGUMENT;
    }
    return copy_records(snapshot->effects, snapshot->effects_info.count, sizeof *out,
                        out, capacity, required);
}
