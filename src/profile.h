/*
 * Version-pinned client profiles.
 *
 * tools/generate_profile.py produces the layout macros (profile_generated.h)
 * and the profile tables (profile_generated.c) from profile JSON files. The
 * reader only follows offsets after the executable hash and every code
 * signature of a profile match.
 */
#ifndef RS3_PROFILE_H
#define RS3_PROFILE_H

#include <stddef.h>
#include <stdint.h>

#include "rs3/rs3.h"
#include "profile_generated.h"

/** Expected bytes of the loaded code at one relative virtual address. */
typedef struct profile_signature
{
    uint32_t rva;
    uint32_t length;
    unsigned char bytes[64];
} profile_signature;

/** A reviewed replacement for one original-profile instruction guard. */
typedef struct profile_code_override
{
    profile_signature previous;
    profile_signature current;
} profile_code_override;

/** Relocated static data address, resolved from matching native references. */
typedef struct profile_rva_mapping
{
    uint32_t previous;
    uint32_t current;
} profile_rva_mapping;

/** Executable-specific addresses of one supported client build. */
typedef struct client_profile
{
    const char *sha256;        /**< Lowercase hexadecimal SHA-256 of rs2client.exe. */
    const char *version;       /**< Full version label. */
    const char *short_version; /**< Label copied into rs3_info.client_version. */
    const profile_signature *signatures;
    size_t signature_count;
    uint32_t registry_rva;                    /**< Domain registry of the player/client contexts. */
    uint32_t player_handler_rva;              /**< Callback that owns the player domain. */
    uint32_t client_handler_rva;              /**< Callback that owns the client domain. */
    uint32_t client_vtable_rva;               /**< Virtual table of the client context. */
    uint32_t npc_manager_vtable_rva;          /**< Virtual table of the NPC manager. */
    uint32_t npc_entity_vtable_rva;           /**< Virtual table of an NPC actor. */
    uint32_t npc_animation_vtable_rva;        /**< Animation component; 0 when unverified. */
    uint32_t npc_action_stamp_offset;         /**< Actor action application stamp; 0 when absent. */
    uint32_t player_actor_vtable_rva;         /**< Local player actor; 0 when unverified. */
    uint32_t scene_location_vtable_rva;       /**< Scene location class; 0 when unmapped. */
    uint32_t scene_location_grid_getter_rva;  /**< Guarded location coordinate getter. */
    uint32_t scene_location_map_iterator_rva; /**< Guarded map-square row traversal. */
    uint32_t terrain_getter_guard_rva;        /**< Guarded terrain availability predicate. */
    int has_position; /**< Nonzero when the player tile layout is verified. */
    const profile_code_override *code_overrides;
    size_t code_override_count;
    const profile_rva_mapping *rva_relocations;
    size_t rva_relocation_count;
} client_profile;

/** Each reviewed executable digest selects one exact set of loaded-code guards. */
typedef struct profile_identity
{
    const char *sha256;
    const client_profile *profile;
} profile_identity;

extern const profile_identity profile_identities[];
extern const size_t profile_identity_count;

/** Original 951-3 executable. */
extern const client_profile profile_primary;
/** Compatibility Mode executable with the same combat layout and a player tile. */
extern const client_profile profile_compatibility;
/** 951-4 acquisition profile; original-profile combat calibration is not inherited. */
extern const client_profile profile_updated;
/** 952-4 acquisition profile; combat semantics require separate live evidence. */
extern const client_profile profile_952_4;
/** 952-5 acquisition profile; combat semantics require separate live evidence. */
extern const client_profile profile_952_5;
/** Variable IDs in enum rs3_variable order. */
extern const uint32_t profile_variable_ids[RS3_VARIABLE_COUNT];

/** Whether original-family acquisition layouts have been independently mapped for this profile. */
int profile_uses_primary_layout(const client_profile *profile);

/** Whether this acquisition update uses independent guards and no inherited effect calibration. */
int profile_has_independent_guards(const client_profile *profile);

/** Resolve an original-family static RVA, returning zero for an unmapped update address. */
uint32_t profile_resolve_rva(const client_profile *profile, uint32_t original_rva);

/** Match the exact profile-specific loaded guard, including changed relative instruction bytes. */
int profile_code_matches(rs3_context *context, uint32_t original_rva,
                         const unsigned char *original_bytes, size_t length);

#endif /* RS3_PROFILE_H */
