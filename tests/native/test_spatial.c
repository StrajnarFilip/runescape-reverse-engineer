/* Spatial invariants: identity, consistent reads, unknown targets and physical projection. */
#include "fixture.h"
#include "spatial.h"

#include <math.h>
#include <string.h>

#define POSE_PLANE_OFFSET         0x50u
#define POSE_SIZE_OFFSET          0x18cu
#define POSE_QUATERNION_OFFSET    0x1ccu
#define POSE_FINE_OFFSET          0x280u
#define POSE_WORLD_OFFSET         0x60u
#define LOCAL_PLAYER_ACTOR        0x900000ull
#define LOCAL_PLAYER_CONTEXT      0x910000ull
#define LOCAL_PLAYER_INDEX        7u
#define POSITION_GETTER_RVA       0x6ee1f0u
#define FACING_GETTER_RVA         0x44b690u
#define PROJECTION_GUARD_RVA      0x5a34eu
#define PLAYER_TARGET_UID_OFFSET  0x1c4u
#define PLAYER_TARGET_KIND_OFFSET 0x238u
#define TARGET_KIND_GUARD_RVA     0x3fff66u
#define TARGET_UID_GUARD_RVA      0x3fff90u
#define EXPLICIT_NO_TARGET_KIND   127u
#define FIXTURE_VIEWPORT_MANAGER  0x920000ull
#define FIXTURE_ACTOR_WORLD       0x930000ull
#define COMPAT_MATRIX_GUARD_RVA   0x5a31eu
#define COMPAT_VIEWPORT_GUARD_RVA 0x5a371u
#define COMPAT_MANAGER_GUARD_RVA  0x4042e0u

static fixture *pose_fixture(void)
{
    fixture *test_fixture = fixture_create();
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_PLANE_OFFSET, 1);
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_SIZE_OFFSET, 1);
    float fine[3] = {512.0f * 3000.5f, 100.0f, 512.0f * 3001.5f};
    float quaternion[4] = {0, 0, 0, 1};
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR + POSE_FINE_OFFSET, sizeof fine), fine,
           sizeof fine);
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR + POSE_QUATERNION_OFFSET, sizeof quaternion),
           quaternion, sizeof quaternion);
    return test_fixture;
}

static void decodes_pose_but_does_not_fabricate_target(void)
{
    fixture *test_fixture = pose_fixture();
    rs3_actor_spatial pose;
    assert(spatial_decode_actor(test_fixture->context, FIXTURE_ACTOR,
                                profile_primary.npc_entity_vtable_rva, FIXTURE_NPC_RUNTIME_ID,
                                &pose));
    assert(pose.tile.valid && pose.tile.x == 3000 && pose.tile.y == 3001 && pose.tile.plane == 1);
    assert(pose.facing_degrees == 0 && pose.facing_reason == 0);
    assert(!(pose.valid_mask & RS3_SPATIAL_TARGET));
    assert(pose.target_reason == RS3_SPATIAL_UNMAPPED && pose.target_runtime_id == -1);
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + 0x88, FIXTURE_NPC_RUNTIME_ID + 1);
    assert(!spatial_decode_actor(test_fixture->context, FIXTURE_ACTOR,
                                 profile_primary.npc_entity_vtable_rva, FIXTURE_NPC_RUNTIME_ID,
                                 &pose));
    assert(!pose.valid_mask);
    fixture_destroy(test_fixture);
}

static void rejects_torn_and_nonfinite_poses(void)
{
    fixture *test_fixture = pose_fixture();
    rs3_actor_spatial pose;
    fixture_mutate_on_read(test_fixture, FIXTURE_ACTOR, 2, FIXTURE_ACTOR + POSE_PLANE_OFFSET, 2);
    assert(!spatial_decode_actor(test_fixture->context, FIXTURE_ACTOR,
                                 profile_primary.npc_entity_vtable_rva, FIXTURE_NPC_RUNTIME_ID,
                                 &pose));
    fixture_clear_mutation(test_fixture);
    float invalid = NAN;
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR + POSE_FINE_OFFSET, sizeof invalid), &invalid,
           sizeof invalid);
    assert(spatial_decode_actor(test_fixture->context, FIXTURE_ACTOR,
                                profile_primary.npc_entity_vtable_rva, FIXTURE_NPC_RUNTIME_ID,
                                &pose));
    assert(!pose.tile.valid && !(pose.valid_mask & RS3_SPATIAL_FINE_POSITION));
    assert(pose.valid_mask & RS3_SPATIAL_FACING);
    fixture_destroy(test_fixture);
}

static void compatibility_npc_tiles_require_the_shared_position_getter(void)
{
    const uint64_t getter = FIXTURE_MODULE_BASE + 0x6ee110u;
    const uint64_t owner_instruction = FIXTURE_MODULE_BASE + 0x38523u;
    const uint64_t player_slot =
        FIXTURE_MODULE_BASE + profile_compatibility.player_actor_vtable_rva + 0xb0u;
    const uint64_t npc_slot =
        FIXTURE_MODULE_BASE + profile_compatibility.npc_entity_vtable_rva + 0xb0u;
    const unsigned char getter_bytes[] = {0x48, 0x8d, 0x81, 0x80, 0x02, 0, 0, 0xc3};
    const unsigned char owner_bytes[] = {0x49, 0x8b, 0x40, 0x08, 0x48, 0x89, 0x41, 0x60};
    fixture *test_fixture = fixture_create_for_profile(&profile_compatibility);
    fixture_add_block(test_fixture, getter, sizeof getter_bytes);
    fixture_add_block(test_fixture, owner_instruction, sizeof owner_bytes);
    fixture_add_block(test_fixture, player_slot, sizeof getter);
    fixture_add_block(test_fixture, npc_slot, sizeof getter);
    memcpy(fixture_bytes(test_fixture, getter, sizeof getter_bytes), getter_bytes,
           sizeof getter_bytes);
    memcpy(fixture_bytes(test_fixture, owner_instruction, sizeof owner_bytes), owner_bytes,
           sizeof owner_bytes);
    fixture_put_u64(test_fixture, player_slot, getter);
    fixture_put_u64(test_fixture, npc_slot, getter);
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_PLANE_OFFSET, 1);
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_SIZE_OFFSET, 2);
    const float fine[] = {512.0f * 15713.5f, 100.0f, 512.0f * 2830.5f};
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR + POSE_FINE_OFFSET, sizeof fine), fine,
           sizeof fine);
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->info.npc_count = 1;
    snapshot->npcs[0].runtime_id = FIXTURE_NPC_RUNTIME_ID;
    test_fixture->context->npcs.staged_actor_addresses[0] = FIXTURE_ACTOR;
    spatial_stage(test_fixture->context, snapshot, FIXTURE_WORLD);
    assert(snapshot->spatial.npc_count == 1);
    const rs3_actor_spatial *pose = &snapshot->npc_spatial[0];
    assert(pose->tile.valid && pose->tile.x == 15712 && pose->tile.y == 2829 &&
           pose->tile.plane == 1);
    assert(pose->facing_reason == RS3_SPATIAL_UNMAPPED && !snapshot->spatial.camera.valid_mask);
    const float outside = 512.0f * (MAX_TILE_COORDINATE + 1.5f);
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR + POSE_FINE_OFFSET, sizeof outside), &outside,
           sizeof outside);
    spatial_stage(test_fixture->context, snapshot, FIXTURE_WORLD);
    assert(!pose->tile.valid);
    fixture_put_u64(test_fixture, npc_slot, getter + 1);
    spatial_stage(test_fixture->context, snapshot, FIXTURE_WORLD);
    assert(snapshot->spatial.status == RS3_UNAVAILABLE && snapshot->spatial.npc_count == 0);
    fixture_destroy(test_fixture);
}

static rs3_camera test_camera(void)
{
    rs3_camera camera = {.valid_mask = RS3_CAMERA_COMPLETE,
                         .plane = 1,
                         .viewport_width = 800,
                         .viewport_height = 600,
                         .client_screen_x = 100,
                         .client_screen_y = 200};
    camera.world_to_clip[0] = 1;
    camera.world_to_clip[5] = 1;
    camera.world_to_clip[10] = 1;
    camera.world_to_clip[15] = 1;
    return camera;
}

static void projects_with_physical_origin_and_y_inversion(void)
{
    rs3_camera camera = test_camera();
    rs3_actor_spatial actor = {.valid_mask = RS3_SPATIAL_FINE_POSITION | RS3_SPATIAL_SAME_WORLD,
                               .tile = {1, 0, 0, 1},
                               .fine_x = 0.5f,
                               .fine_height = 0.5f};
    rs3_screen_point point;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(point.valid && point.x == 700 && point.y == 350);
    actor.valid_mask &= ~RS3_SPATIAL_SAME_WORLD;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_WRONG_WORLD);
    actor.valid_mask |= RS3_SPATIAL_SAME_WORLD;
    camera.valid_mask &= ~RS3_CAMERA_PHYSICAL_ORIGIN;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK && !point.valid);
    camera = test_camera();
    actor.fine_x = 2;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_OFF_SCREEN);
    actor.fine_x = 0;
    camera.world_to_clip[15] = -1;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_BEHIND_CAMERA);
}

static void rejects_unknown_height_plane_and_abi(void)
{
    rs3_camera camera = test_camera();
    rs3_position tile = {1, 0, 0, 1};
    rs3_screen_point point;
    assert(rs3_project_tile(&camera, &tile, NAN, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_NONFINITE);
    tile.plane = 2;
    assert(rs3_project_tile(&camera, &tile, 0, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_WRONG_PLANE);
    assert(rs3_project_tile(&camera, &tile, 0, &point, 1) == RS3_E_ABI);
    assert(rs3_spatial_sizeof(RS3_SPATIAL_SIZE_ACTOR) == sizeof(rs3_actor_spatial));
}

static void projects_compatibility_viewport_at_physical_size(void)
{
    rs3_camera camera = test_camera();
    camera.valid_mask |= RS3_CAMERA_SCALED_VIEWPORT;
    camera.reserved[0] = 1200;
    camera.reserved[1] = 900;
    rs3_actor_spatial actor = {.valid_mask = RS3_SPATIAL_FINE_POSITION | RS3_SPATIAL_SAME_WORLD,
                               .tile = {1, 0, 0, 1},
                               .fine_x = 0.5f,
                               .fine_height = 0.5f};
    rs3_screen_point point;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(point.valid && point.x == 1000 && point.y == 425);
    camera.reserved[1] = 0;
    assert(rs3_project_actor(&camera, &actor, 0, &point, sizeof point) == RS3_OK);
    assert(!point.valid && point.reason == RS3_SPATIAL_WINDOW_UNKNOWN);
}

static void snapshot_accessors_enforce_capacity_and_preserve_identity(void)
{
    fixture *test_fixture = pose_fixture();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->spatial.npc_count = 1;
    snapshot->spatial.sample_sequence = 77;
    snapshot->npc_spatial[0].instance_id = 99;
    uint32_t required = 0;
    rs3_actor_spatial actor;
    rs3_spatial_info info;
    assert(rs3_snapshot_npc_spatial(snapshot, NULL, 0, &required) == RS3_E_BUFFER && required == 1);
    assert(rs3_snapshot_npc_spatial(snapshot, &actor, 1, &required) == RS3_OK &&
           actor.instance_id == 99);
    assert(rs3_snapshot_spatial(snapshot, &info, sizeof info) == RS3_OK &&
           info.sample_sequence == 77);
    assert(rs3_snapshot_spatial(snapshot, &info, 1) == RS3_E_ABI);
    fixture_destroy(test_fixture);
}

/** Build a complete frame with separate player/NPC actors and pinned spatial instructions. */
static fixture *player_pose_fixture_for(const client_profile *profile)
{
    fixture *test_fixture = fixture_create_for_profile(profile);
    fixture_add_block(test_fixture, LOCAL_PLAYER_ACTOR, LAYOUT_LOCAL_ACTOR_HITMARKS_OFFSET + 8);
    fixture_add_block(test_fixture, LOCAL_PLAYER_CONTEXT, LAYOUT_LOCAL_ACTOR_OVERRIDE_OFFSET + 8);
    fixture_put_u64(test_fixture, FIXTURE_WORLD + LAYOUT_LOCAL_ACTOR_CONTEXT_OFFSET,
                    LOCAL_PLAYER_CONTEXT);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_CONTEXT, FIXTURE_WORLD);
    fixture_put_u32(test_fixture, LOCAL_PLAYER_CONTEXT + LAYOUT_LOCAL_ACTOR_INDEX_OFFSET,
                    LOCAL_PLAYER_INDEX);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_CONTEXT + LAYOUT_LOCAL_ACTOR_OVERRIDE_OFFSET,
                    LOCAL_PLAYER_ACTOR);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_ACTOR,
                    FIXTURE_MODULE_BASE + profile->player_actor_vtable_rva);
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + LAYOUT_LOCAL_ACTOR_RUNTIME_ID_OFFSET,
                    LOCAL_PLAYER_INDEX);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_ACTOR + POSE_WORLD_OFFSET, FIXTURE_WORLD);
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + POSE_PLANE_OFFSET, 1);
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + POSE_SIZE_OFFSET, 1);
    const float fine[] = {512.0f * 3000.5f, 100.0f, 512.0f * 3001.5f};
    const float quaternion[] = {0, 0, 0, 1};
    const uint64_t actors[] = {LOCAL_PLAYER_ACTOR, FIXTURE_ACTOR};
    for (unsigned index = 0; index < sizeof actors / sizeof *actors; index++)
    {
        memcpy(fixture_bytes(test_fixture, actors[index] + POSE_FINE_OFFSET, sizeof fine), fine,
               sizeof fine);
        memcpy(
            fixture_bytes(test_fixture, actors[index] + POSE_QUATERNION_OFFSET, sizeof quaternion),
            quaternion, sizeof quaternion);
    }
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_PLANE_OFFSET, 1);
    fixture_put_u32(test_fixture, FIXTURE_ACTOR + POSE_SIZE_OFFSET, 1);
    const unsigned char position_guard[] = {0x48, 0x8d, 0x81, 0x80, 2, 0, 0, 0xc3};
    const unsigned char facing_guard[] = {0x48, 0x83, 0xec, 0x68, 0xf3, 0x0f, 0x10, 0x69, 0x1c};
    const unsigned char projection_guard[] = {0x0f, 0x59, 0x81, 0, 0x39, 1, 0};
    const uint32_t guard_rvas[] = {POSITION_GETTER_RVA, FACING_GETTER_RVA, PROJECTION_GUARD_RVA};
    const unsigned char *guards[] = {position_guard, facing_guard, projection_guard};
    const size_t guard_sizes[] = {sizeof position_guard, sizeof facing_guard,
                                  sizeof projection_guard};
    for (unsigned guard = 0; guard < sizeof guard_rvas / sizeof guard_rvas[0]; guard++)
    {
        uint64_t address = FIXTURE_MODULE_BASE + guard_rvas[guard];
        fixture_add_block(test_fixture, address, guard_sizes[guard]);
        memcpy(fixture_bytes(test_fixture, address, guard_sizes[guard]), guards[guard],
               guard_sizes[guard]);
    }
    return test_fixture;
}

static fixture *player_pose_fixture(void)
{
    return player_pose_fixture_for(&profile_primary);
}

static fixture *compatibility_pose_fixture_for(const client_profile *profile)
{
    fixture *test_fixture = player_pose_fixture_for(profile);
    const unsigned char position[] = {0x48, 0x8d, 0x81, 0x80, 2, 0, 0, 0xc3};
    const unsigned char owner[] = {0x49, 0x8b, 0x40, 8, 0x48, 0x89, 0x41, 0x60};
    const uint64_t getter = FIXTURE_MODULE_BASE + profile->position_getter_rva;
    const uint64_t owner_guard = FIXTURE_MODULE_BASE + profile->world_owner_rva;
    fixture_add_block(test_fixture, getter, sizeof position);
    fixture_add_block(test_fixture, owner_guard, sizeof owner);
    memcpy(fixture_bytes(test_fixture, getter, sizeof position), position, sizeof position);
    memcpy(fixture_bytes(test_fixture, owner_guard, sizeof owner), owner, sizeof owner);
    const uint32_t vtables[] = {profile->player_actor_vtable_rva, profile->npc_entity_vtable_rva};
    for (unsigned index = 0; index < sizeof vtables / sizeof *vtables; index++)
    {
        uint64_t slot = FIXTURE_MODULE_BASE + vtables[index] + 0xb0;
        fixture_add_block(test_fixture, slot, sizeof(uint64_t));
        fixture_put_u64(test_fixture, slot, getter);
    }
    return test_fixture;
}

static fixture *compatibility_pose_fixture(void)
{
    return compatibility_pose_fixture_for(&profile_compatibility);
}

static void compatibility_camera_requires_the_pinned_layout(void)
{
    fixture *test_fixture = compatibility_pose_fixture();
    const unsigned char matrix[] = {0x0f, 0x59, 0x81, 0, 0x39, 1, 0};
    const unsigned char manager[] = {0x48, 0x8b, 0x90, 0xe8, 0x99, 1, 0};
    const unsigned char viewport[] = {
        0xf3, 0x41, 0x0f, 0x2a, 0x80, 0x8c, 0,    0,    0,    0xf3, 0x0f, 0x59, 0x15,
        0x6e, 0x92, 0x58, 1,    0xf3, 0x41, 0x0f, 0x2a, 0x88, 0x84, 0,    0,    0,
    };
    const uint32_t rvas[] = {COMPAT_MATRIX_GUARD_RVA, COMPAT_MANAGER_GUARD_RVA,
                             COMPAT_VIEWPORT_GUARD_RVA};
    const unsigned char *guards[] = {matrix, manager, viewport};
    const size_t sizes[] = {sizeof matrix, sizeof manager, sizeof viewport};
    for (unsigned index = 0; index < sizeof guards / sizeof *guards; index++)
    {
        uint64_t address = FIXTURE_MODULE_BASE + rvas[index];
        fixture_add_block(test_fixture, address, sizes[index]);
        memcpy(fixture_bytes(test_fixture, address, sizes[index]), guards[index], sizes[index]);
    }
    const uint32_t world_matrix_offset = 0x13900;
    const uint32_t scene_manager_offset = 0x199e8;
    const uint32_t viewport_offset = 0x84;
    rs3_camera sample = test_camera();
    fixture_add_block(test_fixture, FIXTURE_ACTOR_WORLD + world_matrix_offset,
                      sizeof sample.world_to_clip);
    memcpy(fixture_bytes(test_fixture, FIXTURE_ACTOR_WORLD + world_matrix_offset,
                         sizeof sample.world_to_clip),
           sample.world_to_clip, sizeof sample.world_to_clip);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_ACTOR + POSE_WORLD_OFFSET, FIXTURE_ACTOR_WORLD);
    fixture_add_block(test_fixture, FIXTURE_WORLD + scene_manager_offset, sizeof(uint64_t));
    fixture_put_u64(test_fixture, FIXTURE_WORLD + scene_manager_offset, FIXTURE_VIEWPORT_MANAGER);
    const int32_t viewport_bounds[] = {0, 0, 2560, 1377};
    fixture_add_block(test_fixture, FIXTURE_VIEWPORT_MANAGER + viewport_offset,
                      sizeof viewport_bounds);
    memcpy(fixture_bytes(test_fixture, FIXTURE_VIEWPORT_MANAGER + viewport_offset,
                         sizeof viewport_bounds),
           viewport_bounds, sizeof viewport_bounds);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    const rs3_spatial_info *spatial = &test_fixture->snapshot->spatial;
    assert(spatial->player.tile.valid && !(spatial->player.valid_mask & RS3_SPATIAL_FACING));
    assert(spatial->camera.valid_mask & RS3_CAMERA_MATRIX);
    assert(spatial->camera.valid_mask & RS3_CAMERA_VIEWPORT);
    assert(spatial->camera.viewport_width == 2560 && spatial->camera.viewport_height == 1377);
    fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + COMPAT_MANAGER_GUARD_RVA, 1)[0] = 0;
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(spatial->player.tile.valid && !spatial->camera.valid_mask);
    fixture_destroy(test_fixture);
}

static void pointer_payload_for(const client_profile *profile)
{
    fixture *test_fixture = compatibility_pose_fixture_for(profile);
    const uint64_t menu = 0x940000, entries = 0x950000, entry = 0x960000;
    const uint64_t guard = FIXTURE_MODULE_BASE + profile->menu_guard_rva;
    const uint64_t walk_action = FIXTURE_MODULE_BASE + profile->walk_action_rva;
    const uint32_t data_offset = 0x48;
    const unsigned char cycle_increment[] = {0xff, 0x81, 0xd0, 0x21, 0, 0};
    fixture_add_block(test_fixture, guard, sizeof cycle_increment);
    memcpy(fixture_bytes(test_fixture, guard, sizeof cycle_increment), cycle_increment,
           sizeof cycle_increment);
    fixture_add_block(test_fixture, menu, 0x21d8);
    fixture_add_block(test_fixture, entries, 16);
    fixture_add_block(test_fixture, entry, 0x54);
    fixture_add_block(test_fixture, walk_action + 0x40, sizeof(uint32_t));
    fixture_put_u64(test_fixture, FIXTURE_WORLD + 0x19938, menu);
    fixture_put_u64(test_fixture, menu, FIXTURE_MODULE_BASE + profile->menu_vtable_rva);
    fixture_put_u64(test_fixture, menu + 8, FIXTURE_WORLD);
    fixture_put_u64(test_fixture, menu + 0x90, entries);
    fixture_put_u64(test_fixture, menu + 0x98, entries + 16);
    fixture_put_u64(test_fixture, menu + 0x21d0, 24);
    fixture_put_u64(test_fixture, entries + 8, entry);
    fixture_put_u64(test_fixture, entry + 0x38, walk_action);
    fixture_put_u32(test_fixture, walk_action + 0x40, 23);
    fixture_put_u32(test_fixture, entry + data_offset + 4, 13266);
    fixture_put_u32(test_fixture, entry + data_offset + 8, 5095);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    rs3_pointer_walk walk;
    assert(rs3_snapshot_pointer_walk(test_fixture->snapshot, &walk, sizeof walk) == RS3_OK);
    assert(walk.valid && walk.menu_cycle == 24 && walk.action == 23);
    assert(walk.tile.valid && walk.tile.x == 13266 && walk.tile.y == 5095 && walk.tile.plane == 1);
    test_fixture->snapshot->info.status = RS3_AVAILABLE;
    assert(rs3_snapshot_revolution_menu(NULL) == -1);
    assert(rs3_snapshot_revolution_menu(test_fixture->snapshot) == 0);
    rs3_position tile;
    assert(rs3_snapshot_pointer_object(NULL, &tile, sizeof tile) == -1);
    assert(rs3_snapshot_pointer_object(test_fixture->snapshot, &tile, 1) == -1);
    assert(rs3_snapshot_pointer_object(test_fixture->snapshot, &tile, sizeof tile) == -1);
    const uint64_t object_action = FIXTURE_MODULE_BASE + 0x16c7dc0;
    fixture_add_block(test_fixture, object_action + 0x40, sizeof(uint32_t));
    fixture_put_u32(test_fixture, object_action + 0x40, 2);
    fixture_put_u64(test_fixture, entry + 0x38, object_action);
    fixture_put_u32(test_fixture, entry + data_offset, 69829);
    fixture_put_u32(test_fixture, entry + data_offset + 4, 3296);
    fixture_put_u32(test_fixture, entry + data_offset + 8, 3184);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_object(test_fixture->snapshot, &tile, sizeof tile) ==
           (profile == &profile_6b17ed95 ? 69829 : -1));
    if (profile == &profile_6b17ed95)
    {
        assert(tile.valid && tile.x == 3296 && tile.y == 3184 && tile.plane == 1);
    }
    assert(!test_fixture->snapshot->pointer_walk.tile.valid);
    fixture_put_u32(test_fixture, object_action + 0x40, 3);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_object(test_fixture->snapshot, &tile, sizeof tile) == -1);
    fixture_put_u64(test_fixture, entry + 0x38, walk_action);

    fixture_put_u32(test_fixture, entry + data_offset, 1);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_object(test_fixture->snapshot, &tile, sizeof tile) == -1);
    assert(rs3_snapshot_pointer_walk(test_fixture->snapshot, &walk, sizeof walk) == RS3_OK);
    assert(walk.valid && walk.action == 23 && !walk.tile.valid);

    /* A component ID alone cannot authorize an arbitrary button or the other action type. */
    const uint64_t button = FIXTURE_MODULE_BASE + 0x16c8d10;
    const uint64_t dialog = FIXTURE_MODULE_BASE + 0x16c8c20;
    const int32_t gear = 1431 << 16;
    const int32_t yes = (847 << 16) | 22;
    int32_t child = 0;
    assert(rs3_snapshot_pointer_component(NULL, &child) == -1);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, &child) == -1);
    fixture_add_block(test_fixture, button + 0x40, sizeof(uint32_t));
    fixture_add_block(test_fixture, dialog + 0x40, sizeof(uint32_t));
    fixture_put_u32(test_fixture, button + 0x40, 57);
    fixture_put_u32(test_fixture, dialog + 0x40, 30);
    fixture_put_u64(test_fixture, entry + 0x38, button);
    fixture_put_u32(test_fixture, entry + data_offset + 4, 5);
    fixture_put_u32(test_fixture, entry + data_offset + 8, gear);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, NULL) == -1);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, &child) ==
           (profile == &profile_6b17ed95 ? gear : -1));
    assert(profile != &profile_6b17ed95 || child == 5);
    fixture_put_u64(test_fixture, entry + 0x38, dialog);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, &child) == -1);
    fixture_put_u32(test_fixture, entry + data_offset, 0);
    fixture_put_u32(test_fixture, entry + data_offset + 4, UINT32_MAX);
    fixture_put_u32(test_fixture, entry + data_offset + 8, yes);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, &child) ==
           (profile == &profile_6b17ed95 ? yes : -1));
    assert(profile != &profile_6b17ed95 || child == -1);
    fixture_put_u32(test_fixture, dialog + 0x40, 57);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_component(test_fixture->snapshot, &child) == -1);

    fixture_put_u32(test_fixture, entry + data_offset, 0);
    fixture_put_u64(test_fixture, entry + 0x38, walk_action);
    fixture_put_u32(test_fixture, entry + data_offset + 4, 3296);
    fixture_put_u32(test_fixture, entry + data_offset + 8, 3184);
    fixture_put_u64(test_fixture, LOCAL_PLAYER_ACTOR + POSE_WORLD_OFFSET, 0);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_pointer_walk(test_fixture->snapshot, &walk, sizeof walk) == RS3_OK);
    assert(walk.valid && walk.action == 23 && !walk.tile.valid);

    /* Open menu rows are stored in reverse display order, separately from the hover vector. */
    const uint64_t rows = 0x970000;
    const uint64_t secondary = FIXTURE_MODULE_BASE + 0x16c8d60;
    const char revolution[] = "Combat Mode: Revolution";
    fixture_add_block(test_fixture, rows, 11 * 16);
    fixture_add_block(test_fixture, secondary + 0x40, sizeof(uint32_t));
    fixture_put_u32(test_fixture, secondary + 0x40, 1007);
    fixture_put_u64(test_fixture, menu + 0x1470, rows);
    fixture_put_u64(test_fixture, menu + 0x1478, rows + 11 * 16);
    fixture_put_u64(test_fixture, rows + 3 * 16 + 8, entry);
    fixture_put_u32(test_fixture, menu + 0x17b0, 1);
    fixture_put_u64(test_fixture, entry + 0x38, secondary);
    fixture_put_u32(test_fixture, entry + data_offset, 8);
    fixture_put_u32(test_fixture, entry + data_offset + 4, UINT32_MAX);
    fixture_put_u32(test_fixture, entry + data_offset + 8, (1430u << 16) | 256u);
    memcpy(fixture_bytes(test_fixture, entry + 0x18, sizeof revolution), revolution,
           sizeof revolution);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(!test_fixture->snapshot->pointer_walk.valid);
    assert(rs3_snapshot_revolution_menu(test_fixture->snapshot) ==
           (profile == &profile_6b17ed95 ? 1 : -1));
    fixture_put_u32(test_fixture, entry + data_offset, 9);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_revolution_menu(test_fixture->snapshot) == -1);
    fixture_put_u32(test_fixture, entry + data_offset, 8);
    fixture_mutate_on_read(test_fixture, entry, 2, entry + 0x18, 0);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_revolution_menu(test_fixture->snapshot) == -1);
    fixture_clear_mutation(test_fixture);
    spatial_stage(test_fixture->context, test_fixture->snapshot, FIXTURE_WORLD);
    assert(rs3_snapshot_revolution_menu(test_fixture->snapshot) == -1);
    fixture_destroy(test_fixture);
}

static void scene_walk_uses_the_local_plane(void)
{
    pointer_payload_for(&profile_compatibility);
    pointer_payload_for(&profile_6b17ed95);
}

static void original_position_and_hit_channel_share_committed_player(void)
{
    fixture *test_fixture = player_pose_fixture();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    assert(fixture_decode(test_fixture));
    assert(snapshot->player_hit_info.status == RS3_AVAILABLE);
    assert(snapshot->player_hit_info.player_index == LOCAL_PLAYER_INDEX);
    assert(snapshot->spatial.player.instance_id == snapshot->player_hit_info.instance_id);
    assert(snapshot->spatial.player.instance_id != 0);
    rs3_position position;
    assert(rs3_snapshot_position(snapshot, &position, sizeof position) == RS3_OK);
    assert(position.valid && position.x == 3000 && position.y == 3001 && position.plane == 1);
    assert(memcmp(&position, &snapshot->spatial.player.tile, sizeof position) == 0);
    float next_position[3] = {512.0f * 3002.5f, 100.0f, 512.0f * 3004.5f};
    memcpy(fixture_bytes(test_fixture, LOCAL_PLAYER_ACTOR + POSE_FINE_OFFSET, sizeof next_position),
           next_position, sizeof next_position);
    assert(fixture_decode(test_fixture));
    assert(snapshot->position.x == 3002 && snapshot->position.y == 3004);
    /* A code guard failure clears both position views, while hit sampling can continue. */
    fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + POSITION_GETTER_RVA, 1)[0] = 0;
    assert(fixture_decode(test_fixture));
    assert(snapshot->spatial.status == RS3_UNAVAILABLE && !snapshot->position.valid);
    assert(!snapshot->spatial.player.tile.valid && !snapshot->spatial.player.instance_id);
    assert(snapshot->player_hit_info.status == RS3_AVAILABLE);
    fixture_destroy(test_fixture);
}

static void rejects_pose_from_actor_different_from_hit_channel(void)
{
    fixture *test_fixture = player_pose_fixture();
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->player_actor_address = LOCAL_PLAYER_ACTOR + 8;
    snapshot->player_hit_info.status = RS3_AVAILABLE;
    snapshot->player_hit_info.player_index = LOCAL_PLAYER_INDEX;
    snapshot->player_hit_info.instance_id = 99;
    spatial_stage(test_fixture->context, snapshot, FIXTURE_WORLD);
    spatial_commit(test_fixture->context, snapshot);
    assert(!snapshot->spatial.player.tile.valid && !snapshot->position.valid);
    assert(!snapshot->spatial.player.instance_id);
    assert(snapshot->spatial.player.tile_reason == RS3_READ_FAILED);
    fixture_destroy(test_fixture);
}

static void spatial_commit_preserves_compatibility_position_decoder(void)
{
    fixture *test_fixture = fixture_create_for_profile(&profile_compatibility);
    rs3_snapshot *snapshot = test_fixture->snapshot;
    snapshot->position = (rs3_position){1, 3166, 3200, 0};
    spatial_stage(test_fixture->context, snapshot, FIXTURE_WORLD);
    spatial_commit(test_fixture->context, snapshot);
    assert(snapshot->spatial.status == RS3_UNAVAILABLE);
    assert(snapshot->position.valid && snapshot->position.x == 3166);
    fixture_destroy(test_fixture);
}

static fixture *player_target_fixture(void)
{
    fixture *test_fixture = player_pose_fixture();
    const unsigned char kind_guard[] = {0x80, 0xb9, 0x38, 0x02, 0, 0, 0x7f};
    const unsigned char uid_guard[] = {0x0f, 0xb6, 0x81, 0x38, 0x02, 0, 0,
                                       0x48, 0x63, 0x91, 0xc4, 0x01, 0, 0};
    fixture_add_block(test_fixture, FIXTURE_MODULE_BASE + TARGET_KIND_GUARD_RVA, sizeof kind_guard);
    fixture_add_block(test_fixture, FIXTURE_MODULE_BASE + TARGET_UID_GUARD_RVA, sizeof uid_guard);
    memcpy(
        fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + TARGET_KIND_GUARD_RVA, sizeof kind_guard),
        kind_guard, sizeof kind_guard);
    memcpy(
        fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + TARGET_UID_GUARD_RVA, sizeof uid_guard),
        uid_guard, sizeof uid_guard);
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_UID_OFFSET,
                    FIXTURE_NPC_RUNTIME_ID);
    fixture_bytes(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_KIND_OFFSET, 1)[0] =
        RS3_SPATIAL_TARGET_NPC;
    return test_fixture;
}

static void decodes_npc_target_changes_and_explicit_clear(void)
{
    fixture *test_fixture = player_target_fixture();
    assert(fixture_decode(test_fixture));
    rs3_actor_spatial *player = &test_fixture->snapshot->spatial.player;
    assert(player->valid_mask & RS3_SPATIAL_TARGET);
    assert(player->target_kind == RS3_SPATIAL_TARGET_NPC);
    assert(player->target_runtime_id == FIXTURE_NPC_RUNTIME_ID && !player->target_reason);
    assert(!(test_fixture->snapshot->npc_spatial[0].valid_mask & RS3_SPATIAL_TARGET));
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_UID_OFFSET,
                    FIXTURE_NPC_RUNTIME_ID + 1);
    assert(fixture_decode(test_fixture));
    assert(player->target_runtime_id == FIXTURE_NPC_RUNTIME_ID + 1);
    fixture_bytes(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_KIND_OFFSET, 1)[0] =
        EXPLICIT_NO_TARGET_KIND;
    assert(fixture_decode(test_fixture));
    assert(player->valid_mask & RS3_SPATIAL_TARGET);
    assert(player->target_kind == RS3_SPATIAL_TARGET_NONE && player->target_runtime_id == -1);
    fixture_destroy(test_fixture);
}

static void unknown_target_kinds_and_out_of_range_ids_stay_unknown(void)
{
    fixture *test_fixture = player_target_fixture();
    fixture_bytes(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_KIND_OFFSET, 1)[0] = 2;
    assert(fixture_decode(test_fixture));
    rs3_actor_spatial *player = &test_fixture->snapshot->spatial.player;
    assert(!(player->valid_mask & RS3_SPATIAL_TARGET));
    assert(player->target_reason == RS3_SPATIAL_UNMAPPED);
    fixture_bytes(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_KIND_OFFSET, 1)[0] =
        RS3_SPATIAL_TARGET_NPC;
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_UID_OFFSET, UINT32_MAX);
    assert(fixture_decode(test_fixture));
    assert(!(player->valid_mask & RS3_SPATIAL_TARGET));
    fixture_put_u32(test_fixture, LOCAL_PLAYER_ACTOR + PLAYER_TARGET_UID_OFFSET,
                    (uint32_t)UINT16_MAX + 1);
    assert(fixture_decode(test_fixture));
    assert(!(player->valid_mask & RS3_SPATIAL_TARGET));
    fixture_destroy(test_fixture);
}

static void target_read_tearing_and_failed_guard_preserve_pose_only(void)
{
    fixture *test_fixture = player_target_fixture();
    fixture_mutate_on_read(test_fixture, LOCAL_PLAYER_ACTOR, 2,
                           LOCAL_PLAYER_ACTOR + PLAYER_TARGET_UID_OFFSET,
                           FIXTURE_NPC_RUNTIME_ID + 1);
    rs3_actor_spatial actor;
    assert(spatial_decode_actor(test_fixture->context, LOCAL_PLAYER_ACTOR,
                                profile_primary.player_actor_vtable_rva, LOCAL_PLAYER_INDEX,
                                &actor));
    assert(actor.valid_mask & RS3_SPATIAL_TILE);
    assert(!(actor.valid_mask & RS3_SPATIAL_TARGET) && actor.target_reason == RS3_READ_FAILED);
    fixture_clear_mutation(test_fixture);
    fixture_bytes(test_fixture, FIXTURE_MODULE_BASE + TARGET_KIND_GUARD_RVA, 1)[0] = 0;
    assert(spatial_decode_actor(test_fixture->context, LOCAL_PLAYER_ACTOR,
                                profile_primary.player_actor_vtable_rva, LOCAL_PLAYER_INDEX,
                                &actor));
    assert(actor.valid_mask & RS3_SPATIAL_TILE);
    assert(!(actor.valid_mask & RS3_SPATIAL_TARGET));
    assert(actor.target_reason == RS3_SPATIAL_UNMAPPED);
    fixture_destroy(test_fixture);
}

int main(void)
{
    RUN_TEST(decodes_pose_but_does_not_fabricate_target);
    RUN_TEST(rejects_torn_and_nonfinite_poses);
    RUN_TEST(compatibility_npc_tiles_require_the_shared_position_getter);
    RUN_TEST(projects_with_physical_origin_and_y_inversion);
    RUN_TEST(projects_compatibility_viewport_at_physical_size);
    RUN_TEST(rejects_unknown_height_plane_and_abi);
    RUN_TEST(snapshot_accessors_enforce_capacity_and_preserve_identity);
    RUN_TEST(compatibility_camera_requires_the_pinned_layout);
    RUN_TEST(scene_walk_uses_the_local_plane);
    RUN_TEST(original_position_and_hit_channel_share_committed_player);
    RUN_TEST(rejects_pose_from_actor_different_from_hit_channel);
    RUN_TEST(spatial_commit_preserves_compatibility_position_decoder);
    RUN_TEST(decodes_npc_target_changes_and_explicit_clear);
    RUN_TEST(unknown_target_kinds_and_out_of_range_ids_stay_unknown);
    RUN_TEST(target_read_tearing_and_failed_guard_preserve_pose_only);
    return 0;
}
